# yt-dlp-gui

A simple macOS-first desktop GUI for [`yt-dlp`](https://github.com/yt-dlp/yt-dlp), built with Python + PySide6.

## Features (v1)
- Paste a URL and download video or audio
- Choose quality (Best / 1080p / 720p for video, Best for audio)
- Pick output folder
- Progress display (%, speed, ETA) and cancel
- Output file options:
  - Filename template presets (Title [ID], Title, Title [ID] [date], Channel - Title [ID]) or a custom yt-dlp template
  - Video container: Auto (MP4), MP4, MKV, WebM
  - Audio container: M4A, MP3, Opus, FLAC, or keep the best original stream
  - Audio quality (Best/128/192/320 kbps) and keep-original-file option
- Settings window for dependency status and managed ffmpeg download/update
- Remembers last-used settings
- Auto-detects `ffmpeg` (system PATH or managed app folder); can download a managed macOS copy when needed

## Requirements
- macOS (primary target for v1)
- Python 3.10+ (tested with 3.14)
- `ffmpeg`/`ffprobe` for audio extraction and some video merges
  - The app can download a managed copy into `~/Library/Application Support/yt-dlp-gui/bin/`
- A JavaScript runtime for current YouTube extraction (the app auto-detects `node`, `deno`, `bun`, or `quickjs` on PATH)

## Setup (dev)

```bash
cd yt-dlp-gui
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e .
```

## Run

```bash
python -m yt_dlp_gui
# or
yt-dlp-gui
```

## Notes
- `yt-dlp` is used as a Python library dependency (pinned via your environment / lock practice as needed).
- Managed binaries live in: `~/Library/Application Support/yt-dlp-gui/bin/`
- If macOS quarantines a downloaded binary, the app attempts to remove the `com.apple.quarantine` attribute and verifies with `ffmpeg -version`.

## Project layout

```text
src/yt_dlp_gui/
  app.py            # app bootstrap
  ui/main_window.py # Qt UI
  core/
    downloader.py   # yt-dlp worker + options
    binaries.py     # ffmpeg detection/download (macOS)
    settings.py     # QSettings helpers
```

## License
TBD (pick one before distribution; also review ffmpeg/yt-dlp licensing if bundling).
