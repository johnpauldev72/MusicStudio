import json
import mimetypes
import shutil
import tempfile
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from music_downloader import DEFAULT_OUT_DIR, DEFAULT_SILENCE_DB, download_batch, parse_urls
from music_downloader.compress import CHUNK_SIZE, MAX_UPLOAD_BYTES, compress_file
from music_downloader.cut import cut_video, parse_timestamp
from music_downloader.trim import DEFAULT_LEAD_IN_SEC, DEFAULT_TRIM_DB, trim_audio

PKG_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = PKG_DIR / "templates"
STATIC_DIR = PKG_DIR / "static"

_jinja = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)


def render_page(template_name: str, active_page: str) -> bytes:
    return _jinja.get_template(template_name).render(active_page=active_page).encode("utf-8")


def safe_mp3_path(out_dir: Path, filename: str) -> Path | None:
    """Resolve an MP3 file strictly inside out_dir, blocking path traversal."""
    return safe_file_path(out_dir, filename, allowed_exts={".mp3"})


def safe_file_path(root_dir: Path, filename: str, *, allowed_exts: set[str] | None = None) -> Path | None:
    """Resolve a file strictly inside root_dir, blocking path traversal."""
    root = root_dir.resolve()
    name = Path(filename).name
    if not name or name in (".", ".."):
        return None
    candidate = (root / name).resolve()
    if candidate.parent != root or not candidate.is_file():
        return None
    if allowed_exts is not None and candidate.suffix.lower() not in allowed_exts:
        return None
    return candidate


def _fmt_sec(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


def cleanup_dirs(dirs: list[Path]) -> tuple[int, float]:
    """Delete files inside target directories and return (deleted_count, freed_mb)."""
    deleted = 0
    freed_bytes = 0
    for d in dirs:
        if not d.exists():
            continue
        for p in d.iterdir():
            if p.is_file():
                freed_bytes += p.stat().st_size
                p.unlink(missing_ok=True)
                deleted += 1
    return deleted, round(freed_bytes / (1024 * 1024), 2)


class _State:
    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.trimmed_dir = out_dir / "trimmed"
        self.compressed_dir = out_dir / "compressed"
        self.cut_dir = out_dir.parent / "cut_videos"
        self.uploads_dir = out_dir.parent / "uploads"
        self.lock = threading.Lock()
        self.running = False
        self.status = "Idle"
        self.percent = 0
        self.logs: list[str] = []
        self.t_running = False
        self.t_done = False
        self.t_status = "Idle"
        self.c_running = False
        self.c_done = False
        self.c_status = "Idle"
        self.v_running = False
        self.v_done = False
        self.v_status = "Idle"

    def any_running(self) -> bool:
        with self.lock:
            return self.running or self.t_running or self.c_running or self.v_running

    def add_log(self, msg: str) -> None:
        with self.lock:
            self.logs.append(msg)
            self.logs = self.logs[-100:]

    def snapshot(self) -> dict:
        for d in (self.out_dir, self.trimmed_dir, self.compressed_dir, self.cut_dir, self.uploads_dir):
            d.mkdir(parents=True, exist_ok=True)
        files = sorted(
            (p.name for p in self.out_dir.glob("*.mp3")),
            key=lambda n: (self.out_dir / n).stat().st_mtime,
            reverse=True,
        )
        t_files = sorted(
            (p.name for p in self.trimmed_dir.glob("*.mp3")),
            key=lambda n: (self.trimmed_dir / n).stat().st_mtime,
            reverse=True,
        )
        c_files = sorted(
            (p for p in self.compressed_dir.iterdir() if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        v_files = sorted(
            (p for p in self.cut_dir.glob("*.mp4") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        upload_count = sum(1 for p in self.uploads_dir.iterdir() if p.is_file())
        with self.lock:
            return {
                "running": self.running,
                "status": self.status,
                "percent": self.percent,
                "logs": list(self.logs),
                "files": files,
                "upload_count": upload_count,
                "trim": {
                    "running": self.t_running,
                    "done": self.t_done,
                    "status": self.t_status,
                    "files": t_files,
                },
                "compress": {
                    "running": self.c_running,
                    "done": self.c_done,
                    "status": self.c_status,
                    "files": [{"name": p.name, "size_mb": round(p.stat().st_size / (1024 * 1024), 2)} for p in c_files],
                },
                "cut": {
                    "running": self.v_running,
                    "done": self.v_done,
                    "status": self.v_status,
                    "files": [{"name": p.name, "size_mb": round(p.stat().st_size / (1024 * 1024), 2)} for p in v_files],
                },
            }


def _make_handler(state: _State):
    PAGES = {
        "/": ("download.html", "download"),
        "/trim": ("trim.html", "trim"),
        "/cut": ("cut.html", "cut"),
        "/compress": ("compress.html", "compress"),
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def _json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _stream_file(self, target: Path, content_type: str, *, attachment: bool = False) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(target.stat().st_size))
            if attachment:
                self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
            self.end_headers()
            with target.open("rb") as f:
                shutil.copyfileobj(f, self.wfile, CHUNK_SIZE)

        def _stream_upload(self, max_bytes: int) -> Path | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json(400, {"error": "Invalid Content-Length."})
                return None
            if length <= 0:
                self._json(400, {"error": "Empty upload."})
                return None
            if length > max_bytes:
                self._json(413, {"error": "File exceeds the 1 GB limit."})
                return None

            raw_name = urllib.parse.unquote(self.headers.get("X-Filename", "upload.bin"))
            safe_name = Path(raw_name).name or "upload.bin"
            state.uploads_dir.mkdir(parents=True, exist_ok=True)
            dest = state.uploads_dir / safe_name
            i = 2
            while dest.exists():
                dest = state.uploads_dir / f"{Path(safe_name).stem}_{i}{Path(safe_name).suffix}"
                i += 1
            try:
                remaining = length
                with dest.open("wb") as out:
                    while remaining > 0:
                        chunk = self.rfile.read(min(CHUNK_SIZE, remaining))
                        if not chunk:
                            break
                        out.write(chunk)
                        remaining -= len(chunk)
            except Exception as exc:  # noqa: BLE001
                dest.unlink(missing_ok=True)
                self._json(500, {"error": f"Upload failed: {exc}"})
                return None
            return dest

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path

            if path in PAGES:
                tpl, active = PAGES[path]
                body = render_page(tpl, active)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/static/"):
                name = urllib.parse.unquote(path[len("/static/") :])
                target = safe_file_path(STATIC_DIR, name, allowed_exts={".css", ".js"})
                if not target:
                    self.send_error(404)
                    return
                ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                self._stream_file(target, ctype)
                return

            if path == "/api/status":
                self._json(200, state.snapshot())
                return

            if path.startswith("/files/"):
                name = urllib.parse.unquote(path[len("/files/") :])
                target = safe_mp3_path(state.out_dir, name)
                if not target:
                    self.send_error(404)
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                self._stream_file(target, "audio/mpeg", attachment="download" in qs)
                return

            if path.startswith("/trimmed/"):
                name = urllib.parse.unquote(path[len("/trimmed/") :])
                target = safe_mp3_path(state.trimmed_dir, name)
                if not target:
                    self.send_error(404)
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                self._stream_file(target, "audio/mpeg", attachment="download" in qs)
                return

            if path.startswith("/compressed/"):
                name = urllib.parse.unquote(path[len("/compressed/") :])
                target = safe_file_path(state.compressed_dir, name)
                if not target:
                    self.send_error(404)
                    return
                self._stream_file(target, "application/octet-stream", attachment=True)
                return

            if path.startswith("/cut_videos/"):
                name = urllib.parse.unquote(path[len("/cut_videos/") :])
                target = safe_file_path(state.cut_dir, name, allowed_exts={".mp4"})
                if not target:
                    self.send_error(404)
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                self._stream_file(target, "video/mp4", attachment="download" in qs)
                return

            self.send_error(404)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path == "/api/download":
                self._handle_download()
            elif parsed.path == "/api/trim":
                self._handle_trim(parsed.query)
            elif parsed.path == "/api/cut":
                self._handle_cut(parsed.query)
            elif parsed.path == "/api/compress":
                self._handle_compress(parsed.query)
            elif parsed.path == "/api/cleanup":
                self._handle_cleanup(parsed.query)
            else:
                self.send_error(404)

        def _handle_download(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            try:
                body = json.loads(self.rfile.read(length))
            except json.JSONDecodeError:
                self._json(400, {"error": "Invalid JSON"})
                return

            urls, invalid = parse_urls(body.get("urls", []))
            if not urls:
                self._json(400, {"error": "No valid http/https URLs provided."})
                return

            with state.lock:
                if state.running:
                    self._json(409, {"error": "A batch download is already running."})
                    return
                state.running = True
                state.percent = 0
                state.status = f"Starting {len(urls)} link(s)..."
                state.logs = [f"Queued {len(urls)} link(s)."]
                for bad in invalid:
                    state.logs.append(f"Skipped invalid URL: {bad}")

            trim_silence = bool(body.get("trim_silence", True))
            silence_db = int(body.get("silence_db", DEFAULT_SILENCE_DB))
            trim_non_music = bool(body.get("trim_non_music", True))

            def hook(d: dict) -> None:
                st = d.get("status")
                name = Path(d.get("filename", "")).name
                if st == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    done = d.get("downloaded_bytes") or 0
                    pct = int(done * 100 / total) if total else 0
                    with state.lock:
                        state.percent = pct
                        state.status = f"Downloading: {name} ({pct}%)"
                elif st == "finished":
                    with state.lock:
                        state.percent = 100
                        state.status = f"Trimming & converting to MP3: {name}"
                    state.add_log(f"Processing: {name}")

            def worker() -> None:
                try:
                    rc = download_batch(
                        urls,
                        state.out_dir,
                        trim_silence=trim_silence,
                        silence_db=silence_db,
                        trim_non_music=trim_non_music,
                        progress_hook=hook,
                    )
                    msg = "Batch complete!" if rc == 0 else f"Batch finished with errors (code {rc})."
                    state.add_log(msg)
                    with state.lock:
                        state.status = msg
                        state.percent = 100
                except Exception as exc:  # noqa: BLE001
                    state.add_log(f"Error: {exc}")
                    with state.lock:
                        state.status = f"Error: {exc}"
                finally:
                    with state.lock:
                        state.running = False

            # shortcut: single background thread; switch to a persistent queue if concurrent batches are needed
            threading.Thread(target=worker, daemon=True).start()
            self._json(202, {"queued": len(urls)})

        def _handle_trim(self, query: str) -> None:
            qs = urllib.parse.parse_qs(query)

            def _opt_float(key: str) -> float | None:
                if key not in qs or not qs[key][0].strip():
                    return None
                try:
                    return float(qs[key][0])
                except ValueError:
                    return None

            lead_in = _opt_float("lead_in")
            lead_in = DEFAULT_LEAD_IN_SEC if lead_in is None else lead_in
            db_val = _opt_float("db")
            threshold_db = DEFAULT_TRIM_DB if db_val is None else int(db_val)
            start_sec = _opt_float("start_sec")
            end_sec = _opt_float("end_sec")

            with state.lock:
                if state.t_running:
                    self._json(409, {"error": "A trim job is already running."})
                    return
                state.t_running = True
                state.t_done = False

            if "existing" in qs and qs["existing"][0]:
                src = safe_mp3_path(state.out_dir, qs["existing"][0])
                if not src:
                    with state.lock:
                        state.t_running = False
                    self._json(404, {"error": "Selected track not found."})
                    return
            else:
                src = self._stream_upload(MAX_UPLOAD_BYTES)
                if not src:
                    with state.lock:
                        state.t_running = False
                    return

            with state.lock:
                state.t_status = f"Trimming {src.name} (lead-in {lead_in}s)..."

            def worker() -> None:
                try:
                    dest, orig_d, new_d = trim_audio(
                        src,
                        state.trimmed_dir,
                        threshold_db=threshold_db,
                        lead_in_sec=lead_in,
                        start_sec=start_sec,
                        end_sec=end_sec,
                    )
                    cut = max(0.0, orig_d - new_d)
                    with state.lock:
                        state.t_done = True
                        state.t_status = f"Done: {_fmt_sec(orig_d)} -> {_fmt_sec(new_d)} (trimmed {cut:.1f}s) [{dest.name}]"
                except Exception as exc:  # noqa: BLE001
                    with state.lock:
                        state.t_status = f"Trim failed: {exc}"
                finally:
                    with state.lock:
                        state.t_running = False

            threading.Thread(target=worker, daemon=True).start()
            self._json(202, {"filename": src.name})

        def _handle_compress(self, query: str) -> None:
            with state.lock:
                if state.c_running:
                    self._json(409, {"error": "A compression job is already running."})
                    return
                state.c_running = True
                state.c_done = False

            src = self._stream_upload(MAX_UPLOAD_BYTES)
            if not src:
                with state.lock:
                    state.c_running = False
                return

            qs = urllib.parse.parse_qs(query)
            target_mb: float | None = None
            if "target_mb" in qs:
                try:
                    val = float(qs["target_mb"][0])
                    if val > 0:
                        target_mb = val
                except ValueError:
                    pass

            orig_mb = round(src.stat().st_size / (1024 * 1024), 2)
            with state.lock:
                state.c_status = f"Compressing {src.name} ({orig_mb} MB)..."

            def worker() -> None:
                try:
                    dest = compress_file(src, state.compressed_dir, target_mb=target_mb)
                    new_mb = round(dest.stat().st_size / (1024 * 1024), 2)
                    saved = round((1 - dest.stat().st_size / max(1, src.stat().st_size)) * 100, 1)
                    with state.lock:
                        state.c_done = True
                        state.c_status = f"Done: {orig_mb} MB -> {new_mb} MB ({saved}% smaller) [{dest.name}]"
                except Exception as exc:  # noqa: BLE001
                    with state.lock:
                        state.c_status = f"Compression failed: {exc}"
                finally:
                    with state.lock:
                        state.c_running = False

            threading.Thread(target=worker, daemon=True).start()
            self._json(202, {"filename": src.name, "size_mb": orig_mb})

        def _handle_cut(self, query: str) -> None:
            qs = urllib.parse.parse_qs(query)
            start_raw = qs.get("start", ["0"])[0]
            end_raw = qs.get("end", [""])[0]
            fast_copy = qs.get("fast_copy", ["1"])[0] != "0"

            try:
                start_sec = parse_timestamp(start_raw)
                end_sec = parse_timestamp(end_raw) if end_raw.strip() else None
                if end_sec is not None and end_sec <= start_sec:
                    raise ValueError("End time must be greater than start time.")
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return

            with state.lock:
                if state.v_running:
                    self._json(409, {"error": "A video cut job is already running."})
                    return
                state.v_running = True
                state.v_done = False

            src = self._stream_upload(MAX_UPLOAD_BYTES)
            if not src:
                with state.lock:
                    state.v_running = False
                return

            with state.lock:
                state.v_status = f"Cutting {src.name}..."

            def worker() -> None:
                try:
                    dest, orig_d, new_d = cut_video(
                        src,
                        state.cut_dir,
                        start=start_sec,
                        end=end_sec,
                        fast_copy=fast_copy,
                    )
                    with state.lock:
                        state.v_done = True
                        state.v_status = f"Done: {_fmt_sec(orig_d)} -> {_fmt_sec(new_d)} saved to cut_videos/{dest.name}"
                except Exception as exc:  # noqa: BLE001
                    with state.lock:
                        state.v_status = f"Cut failed: {exc}"
                finally:
                    with state.lock:
                        state.v_running = False

            threading.Thread(target=worker, daemon=True).start()
            self._json(202, {"filename": src.name})

        def _handle_cleanup(self, query: str) -> None:
            if state.any_running():
                self._json(409, {"error": "Cannot clean up while a job is running."})
                return
            qs = urllib.parse.parse_qs(query)
            scope = qs.get("scope", ["uploads"])[0]
            if scope == "all":
                targets = [state.uploads_dir, state.out_dir, state.trimmed_dir, state.compressed_dir, state.cut_dir]
            else:
                targets = [state.uploads_dir]
            deleted, freed_mb = cleanup_dirs(targets)
            self._json(200, {"scope": scope, "deleted": deleted, "freed_mb": freed_mb})

    return Handler


def run_ui(host: str = "127.0.0.1", port: int = 8787, out_dir: Path = DEFAULT_OUT_DIR) -> None:
    state = _State(out_dir)
    server = ThreadingHTTPServer((host, port), _make_handler(state))
    url = f"http://{host}:{port}"
    print(f"Music Studio UI running at {url} (Ctrl+C to stop)")
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
