import lzma
import subprocess
from pathlib import Path

MAX_UPLOAD_BYTES = 1024 * 1024 * 1024  # 1 GB
CHUNK_SIZE = 1024 * 1024  # 1 MB

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".flv", ".wmv"}


def _probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return max(0.1, float(out))


def _unique_dest(out_dir: Path, stem: str, ext: str) -> Path:
    dest = out_dir / f"{stem}_compressed{ext}"
    i = 2
    while dest.exists():
        dest = out_dir / f"{stem}_compressed_{i}{ext}"
        i += 1
    return dest


def compress_file(src: Path, out_dir: Path, *, target_mb: float | None = None) -> Path:
    """Compress audio/video via ffmpeg or any other file via streamed LZMA (.xz)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower()
    stem = src.stem

    if ext in VIDEO_EXTS:
        dest = _unique_dest(out_dir, stem, ".mp4")
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-c:v", "libx265", "-preset", "fast", "-tag:v", "hvc1"]
        if target_mb and target_mb > 0:
            dur = _probe_duration(src)
            audio_k = 64
            # Leave 5% container overhead margin so output stays under target_mb.
            video_k = max(120, int((target_mb * 0.95 * 8192 / dur) - audio_k))
            cmd += ["-b:v", f"{video_k}k", "-maxrate", f"{video_k}k", "-bufsize", f"{video_k * 2}k"]
        else:
            cmd += ["-crf", "30"]
        cmd += ["-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(dest)]
        try:
            subprocess.run(cmd, check=True)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        return dest

    if ext in AUDIO_EXTS:
        dest = _unique_dest(out_dir, stem, ".opus")
        bitrate_k = 64
        if target_mb and target_mb > 0:
            dur = _probe_duration(src)
            bitrate_k = max(24, min(192, int(target_mb * 0.95 * 8192 / dur)))
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-vn", "-c:a", "libopus", "-b:a", f"{bitrate_k}k", str(dest),
        ]
        try:
            subprocess.run(cmd, check=True)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        return dest

    # General files: streamed LZMA extreme compression (no full-file RAM load).
    dest = _unique_dest(out_dir, src.name, ".xz")
    try:
        with src.open("rb") as fin, lzma.open(dest, "wb", preset=9 | lzma.PRESET_EXTREME) as fout:
            while chunk := fin.read(CHUNK_SIZE):
                fout.write(chunk)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return dest
