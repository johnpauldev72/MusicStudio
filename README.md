# Music Studio — Batch Music Downloader & Local Media Toolkit

A lightweight, local-first Python web application and CLI built with **`uv`**, **`yt-dlp`**, **`ffmpeg`**, and **`Jinja2`**. Download music batches from YouTube and other supported sites, auto-trim dead-air intros/outros, cut video clips, and compress large files (up to 1 GB) — all from a clean dark-mode sidebar UI with direct downloads to local storage.

---

## Features

### 1. Batch Music Downloader (`/`)
- Paste multiple song or playlist URLs (one per line) and convert best audio to **192kbps MP3** with embedded metadata.
- **Auto-Trim Dead Air:** Uses a single-pass `ffmpeg` `silenceremove` + `areverse` filter to trim leading and trailing silence without touching quiet sections in the middle of a track.
- **Skip Non-Music Intros/Outros:** Optional built-in **SponsorBlock** (`music_offtopic`, `intro`, `outro`) support to cut talking/skit intros on YouTube music videos.
- **Duplicate Protection:** Tracks completed downloads in `downloads/.downloaded.txt` so re-running a batch skips existing tracks.
- Inline audio preview and direct **Download** link for every MP3.

### 2. Trim Music (`/trim`)
- Trim existing downloaded MP3s or upload any local audio file (`.mp3`, `.wav`, `.flac`, `.m4a`, `.ogg`, `.opus`).
- Keeps a configurable **lead-in (default `2.0s`)** right before the song's actual opening while removing dead-air intro and trailing silence.
- Adjustable sensitivity (`-30 dB` Strict / `-35 dB` Balanced / `-45 dB` Gentle) plus optional **Manual Start / End (seconds)** for tracks with loud spoken intros.
- Saves trimmed MP3s to `downloads/trimmed/` with inline playback and direct download.

### 3. Video Cutter (`/cut`)
- Upload videos up to **1 GB** with an instant in-browser preview player.
- Click **Set Start from Preview** and **Set End from Preview** (or type seconds / `MM:SS` / `HH:MM:SS`).
- Supports **Fast Lossless Cut** (`-c copy`, instant, zero quality loss) or **Frame-Accurate Cut** (re-encode to H.264/AAC MP4).
- Saves cut clips to `cut_videos/` with inline playback and direct download.

### 4. File Compressor (`/compress`)
- Streamed upload and download supporting files **up to 1 GB** without loading the file into RAM.
- Optional **Target max size (MB)** (e.g., shrink a 200 MB video under 99 MB) or leave blank for automatic smallest output:
  - **Video** (`.mp4`, `.mov`, `.mkv`, `.webm`, `.avi`, etc.) → **H.265 (`libx265`) MP4** + 64k AAC
  - **Audio** (`.wav`, `.flac`, `.mp3`, `.m4a`, etc.) → **Opus (`libopus`)**
  - **Other files** (docs, text, logs, binaries) → streamed **LZMA extreme (`.xz`)**
- Saves compressed files to `downloads/compressed/` with before/after size report and direct download.

### 5. Uploads & One-Click Clean Up
- Uploaded source files are stored in `uploads/` (never lost mid-session).
- Sidebar **Clean Up Uploads** and **Clean Up All Files** buttons safely clear storage (blocked while any job is active).

---

## Requirements

- **Python** `>= 3.10`
- **[uv](https://docs.astral.sh/uv/)** (package & environment manager)
- **`ffmpeg`** and **`ffprobe`** installed and available on `PATH`

```bash
# Ubuntu / Debian
sudo apt update && sudo apt install -y ffmpeg

# macOS (Homebrew)
brew install ffmpeg uv
```

---

## Installation

```bash
git clone <YOUR_GITHUB_REPO_URL>
cd music-downloader
uv sync
```

---

## Usage

### Web UI (Recommended)
```bash
uv run music-downloader-ui
# or:
uv run music-downloader --ui
```
Opens **`http://127.0.0.1:8787`** automatically in your browser.

| Route | Tool | Output Folder |
| --- | --- | --- |
| `/` | Batch Music Downloader | `downloads/` |
| `/trim` | Trim Music (Intro & Outro) | `downloads/trimmed/` |
| `/cut` | Video Cutter | `cut_videos/` |
| `/compress` | File Compressor (up to 1 GB) | `downloads/compressed/` |

### CLI Mode (Headless Batch Download)
```bash
# Download all URLs listed in links.txt
uv run music-downloader

# Download specific URLs to a custom folder
uv run music-downloader "https://youtu.be/..." "https://youtu.be/..." -o ~/Music

# Disable auto-trim or SponsorBlock
uv run music-downloader --no-trim-silence --no-trim-non-music
```

---

## Project Structure

```text
music-downloader/
├── pyproject.toml
├── README.md
├── links.txt
├── .gitignore
├── src/music_downloader/
│   ├── __init__.py          # CLI + yt-dlp batch downloader & silence filter
│   ├── trim.py              # Standalone audio intro/outro trimmer
│   ├── cut.py               # Video cutter (lossless & frame-accurate)
│   ├── compress.py          # Streamed 1 GB media/LZMA compressor
│   ├── ui.py                # Local HTTP server, Jinja2 rendering & API endpoints
│   ├── templates/
│   │   ├── base.html        # Shared sidebar layout ({% block %})
│   │   ├── download.html
│   │   ├── trim.html
│   │   ├── cut.html
│   │   └── compress.html
│   └── static/
│       ├── app.css
│       └── app.js
└── tests/
    └── test_downloader.py   # Unit & ffmpeg integration tests
```

---

## Running Tests

```bash
uv run python -m unittest discover -s tests -v
```

---

## Notes & Limitations

- **Local execution only:** Because `yt-dlp` and `ffmpeg` run on the host machine, this app runs locally (`127.0.0.1:8787`) and cannot run on static hosts like GitHub Pages.
- **Media folders are git-ignored:** `uploads/`, `downloads/`, and `cut_videos/` are listed in `.gitignore` so large media files are never committed to GitHub.
- **Fast lossless video cuts** snap to the nearest keyframe and require MP4-compatible codecs; uncheck **Fast lossless cut** for exact frame-level cuts or `.webm`/`.mkv` sources.
