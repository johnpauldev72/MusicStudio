import subprocess
from pathlib import Path

from music_downloader.compress import _probe_duration, _unique_dest

DEFAULT_TRIM_DB = -35
DEFAULT_LEAD_IN_SEC = 2.0
DEFAULT_TRAIL_OUT_SEC = 0.3


def build_trim_filter(
    *,
    threshold_db: int = DEFAULT_TRIM_DB,
    lead_in_sec: float = DEFAULT_LEAD_IN_SEC,
    trail_out_sec: float = DEFAULT_TRAIL_OUT_SEC,
) -> str:
    """Trim dead-air intro (keeping `lead_in_sec` before song opening) and outro."""
    db = max(-60, min(-15, int(threshold_db)))
    lead = max(0.0, min(10.0, float(lead_in_sec)))
    trail = max(0.0, min(5.0, float(trail_out_sec)))
    intro = f"silenceremove=start_periods=1:start_duration=0.3:start_threshold={db}dB:start_silence={lead:.2f}"
    outro = f"silenceremove=start_periods=1:start_duration=0.3:start_threshold={db}dB:start_silence={trail:.2f}"
    return f"{intro},areverse,{outro},areverse"


def trim_audio(
    src: Path,
    out_dir: Path,
    *,
    threshold_db: int = DEFAULT_TRIM_DB,
    lead_in_sec: float = DEFAULT_LEAD_IN_SEC,
    trail_out_sec: float = DEFAULT_TRAIL_OUT_SEC,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> tuple[Path, float, float]:
    """Trim an audio file to MP3 and return (dest_path, orig_seconds, new_seconds)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    orig_dur = _probe_duration(src)
    dest = _unique_dest(out_dir, src.stem, ".mp3")
    dest = dest.with_name(dest.name.replace("_compressed", "_trimmed"))

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if start_sec is not None and start_sec > 0:
        cmd += ["-ss", f"{start_sec:.2f}"]
    if end_sec is not None and end_sec > 0 and (start_sec is None or end_sec > start_sec):
        cmd += ["-to", f"{end_sec:.2f}"]

    cmd += [
        "-i", str(src),
        "-vn",
        "-af", build_trim_filter(threshold_db=threshold_db, lead_in_sec=lead_in_sec, trail_out_sec=trail_out_sec),
        "-c:a", "libmp3lame",
        "-b:a", "192k",
        str(dest),
    ]
    try:
        subprocess.run(cmd, check=True)
    except Exception:
        dest.unlink(missing_ok=True)
        raise

    new_dur = _probe_duration(dest)
    return dest, orig_dur, new_dur
