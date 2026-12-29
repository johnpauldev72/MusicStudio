import subprocess
from pathlib import Path

from music_downloader.compress import _probe_duration, _unique_dest


def parse_timestamp(value: str | float | int) -> float:
    """Parse seconds ('12.5') or 'MM:SS' / 'HH:MM:SS' into non-negative seconds."""
    if isinstance(value, (int, float)):
        sec = float(value)
    else:
        raw = str(value).strip()
        if not raw:
            raise ValueError("Timestamp cannot be empty.")
        parts = raw.split(":")
        if len(parts) == 1:
            sec = float(parts[0])
        elif len(parts) == 2:
            sec = int(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            sec = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        else:
            raise ValueError(f"Invalid timestamp: {value}")
    if sec < 0 or sec != sec:  # NaN check
        raise ValueError(f"Timestamp must be >= 0: {value}")
    return sec


def cut_video(
    src: Path,
    out_dir: Path,
    *,
    start: str | float = 0.0,
    end: str | float | None = None,
    fast_copy: bool = True,
) -> tuple[Path, float, float]:
    """Cut a video clip into out_dir as MP4 and return (dest_path, orig_seconds, new_seconds)."""
    start_sec = parse_timestamp(start)
    end_sec = parse_timestamp(end) if end is not None and str(end).strip() != "" else None
    if end_sec is not None and end_sec <= start_sec:
        raise ValueError("End time must be greater than start time.")

    out_dir.mkdir(parents=True, exist_ok=True)
    orig_dur = _probe_duration(src)
    dest = _unique_dest(out_dir, src.stem, ".mp4")
    dest = dest.with_name(dest.name.replace("_compressed", "_cut"))

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start_sec:.3f}", "-i", str(src)]
    if end_sec is not None:
        cmd += ["-t", f"{end_sec - start_sec:.3f}"]

    if fast_copy:
        cmd += ["-c", "copy", "-avoid_negative_ts", "make_zero"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "fast", "-crf", "22", "-c:a", "aac", "-b:a", "128k"]

    cmd += ["-movflags", "+faststart", str(dest)]
    try:
        subprocess.run(cmd, check=True)
    except Exception:
        dest.unlink(missing_ok=True)
        raise

    new_dur = _probe_duration(dest)
    return dest, orig_dur, new_dur
