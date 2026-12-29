import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp

DEFAULT_LINKS_FILE = Path("links.txt")
DEFAULT_OUT_DIR = Path("downloads")
DEFAULT_SILENCE_DB = -40


def parse_urls(raw_items: list[str]) -> tuple[list[str], list[str]]:
    """Return (valid_urls, invalid_entries), preserving order and deduplicating."""
    valid: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()

    for raw in raw_items:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parsed = urlparse(line)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            if line not in seen:
                seen.add(line)
                valid.append(line)
        else:
            invalid.append(line)

    return valid, invalid


def silence_trim_filter(threshold_db: int = DEFAULT_SILENCE_DB) -> str:
    """Build an ffmpeg audio filter that trims only leading and trailing silence."""
    db = max(-60, min(-15, int(threshold_db)))
    # Reverse-trim-reverse ensures quiet sections in the middle of a song are never cut.
    trim = f"silenceremove=start_periods=1:start_duration=0.1:start_threshold={db}dB:start_silence=0.2"
    return f"{trim},areverse,{trim},areverse"


def build_ydl_opts(
    out_dir: Path,
    *,
    trim_silence: bool = True,
    silence_db: int = DEFAULT_SILENCE_DB,
    trim_non_music: bool = True,
    progress_hook: Callable[[dict], None] | None = None,
) -> dict:
    postprocessors: list[dict] = []
    if trim_non_music:
        postprocessors.append({"key": "SponsorBlock", "categories": ["music_offtopic", "intro", "outro"]})
        postprocessors.append({"key": "ModifyChapters", "remove_sponsor_segments": ["music_offtopic", "intro", "outro"]})
    postprocessors.append(
        {
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }
    )
    postprocessors.append({"key": "FFmpegMetadata"})

    opts: dict = {
        "format": "bestaudio/best",
        "outtmpl": str(out_dir / "%(title)s.%(ext)s"),
        "ignoreerrors": True,
        "windowsfilenames": True,
        "download_archive": str(out_dir / ".downloaded.txt"),
        "postprocessors": postprocessors,
    }
    if trim_silence:
        opts["postprocessor_args"] = {"extractaudio": ["-af", silence_trim_filter(silence_db)]}
    if progress_hook is not None:
        opts["progress_hooks"] = [progress_hook]
    return opts


def download_batch(
    urls: list[str],
    out_dir: Path = DEFAULT_OUT_DIR,
    *,
    trim_silence: bool = True,
    silence_db: int = DEFAULT_SILENCE_DB,
    trim_non_music: bool = True,
    progress_hook: Callable[[dict], None] | None = None,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = build_ydl_opts(
        out_dir,
        trim_silence=trim_silence,
        silence_db=silence_db,
        trim_non_music=trim_non_music,
        progress_hook=progress_hook,
    )
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.download(urls)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Batch music downloader powered by yt-dlp.")
    parser.add_argument("urls", nargs="*", help="Music/playlist URLs to download.")
    parser.add_argument("-f", "--file", type=Path, default=DEFAULT_LINKS_FILE, help="File with one URL per line (default: links.txt).")
    parser.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT_DIR, help="Output folder (default: downloads).")
    parser.add_argument("--no-trim-silence", action="store_true", help="Disable auto-trimming dead air intro/outro.")
    parser.add_argument("--silence-db", type=int, default=DEFAULT_SILENCE_DB, help="Silence threshold in dB, -60 to -15 (default: -40).")
    parser.add_argument("--no-trim-non-music", action="store_true", help="Disable SponsorBlock non-music intro/outro removal.")
    parser.add_argument("--ui", action="store_true", help="Launch the local web UI.")
    args = parser.parse_args(argv)

    if args.ui:
        from music_downloader.ui import run_ui

        run_ui(out_dir=args.out)
        return

    raw_items = list(args.urls)
    if not raw_items:
        if not args.file.exists():
            print(f"No URLs given and {args.file} not found.", file=sys.stderr)
            sys.exit(1)
        raw_items = args.file.read_text(encoding="utf-8").splitlines()

    urls, invalid = parse_urls(raw_items)
    for bad in invalid:
        print(f"Skipping invalid URL: {bad}", file=sys.stderr)
    if not urls:
        print("No valid URLs to download.", file=sys.stderr)
        sys.exit(1)

    print(f"Downloading {len(urls)} link(s) to {args.out}/ ...")
    # shortcut: sequential yt-dlp download; switch to concurrent workers if batches exceed ~50 tracks
    rc = download_batch(
        urls,
        args.out,
        trim_silence=not args.no_trim_silence,
        silence_db=args.silence_db,
        trim_non_music=not args.no_trim_non_music,
    )
    sys.exit(rc)
