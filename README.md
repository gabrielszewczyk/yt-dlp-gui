# yt-dlp-gui

A simple desktop GUI for [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) on **macOS and Windows**, built with Python + PySide6.

## Features

- **Download queue** – add multiple URLs (or drag & drop them), run 1–4 downloads in parallel, retry/reorder/remove items, copy the current options onto selected items, clear finished ones. The queue is persisted between runs.
- **Video or audio** – download video or extract audio.
- **Playlists and channels** – download a single item, an entire playlist (with an optional item range like `1-10`), or an entire channel with:
  - a max-video limit,
  - an upload-date range,
  - lazy playlist processing (starts immediately on huge channels),
  - a download archive that skips videos you already downloaded.
- **Output file options**
  - Video quality: Best / 2160p / 1440p / 1080p / 720p / 480p / 360p.
  - Video codec preference: Auto, H.264, H.265 (HEVC), VP9, AV1 (with automatic fallback).
  - Filename template presets (`Title [ID]`, `Title`, `Title [ID] [date]`, `Channel - Title [ID]`) or a custom yt-dlp template.
  - Folder-sorting filename presets: `Channel / Title [ID]`, `Date / Title [ID]`, `Playlist / Title [ID]`.
  - Video container: Auto (MP4), MP4, MKV, WebM, MOV.
  - Audio container: M4A, MP3, Opus, FLAC, WAV, AAC, ALAC, Vorbis, or keep the best original stream.
  - Audio quality (Best / 128 / 192 / 320 kbps) and a keep-original-file option.
  - **Embed metadata** – writes title, artist (channel), date and description into the file (requires ffmpeg), with optional title/artist/album overrides.
  - **Chapters** – add chapters to the file and/or split the video into one file per chapter.
  - **Embed thumbnail** – cover art in the output file (requires ffmpeg + mutagen).
  - **Subtitles** – download and/or embed, choose languages or `all`, include auto-generated.
  - **SponsorBlock** – remove or mark sponsor/intro/outro segments.
  - A hint warns when the selected audio bitrate is higher than the source (re-encoding won't improve quality).
- **Save location options**
  - Separate remembered folders for video and audio.
  - Folder templates (`Channel / Year`, `Playlist`, `Date`, ... or custom) to sort downloads into subfolders.
  - Optional “ask for folder for each download”.
  - **Template builder** dialog with live preview for both folder and filename templates.
- Advanced options organised into Naming / Extras / Network / Presets tabs.
- **Network options** – cookies from a browser or file, proxy, download rate limit.
- **Presets** – built-in presets plus your own saved presets.
- **History tab** – completed files with Open / Show in Finder actions.
- **Progress and log** – playlist-aware progress:
  - per-download cards (title, progress bar, %, speed, ETA, `item 3/25`),
  - whole-playlist/channel progress in each queue row,
  - an overall queue progress bar and progress in the window title,
  - cancel/stop and a full log.
- **Settings window** – dependency status, managed ffmpeg download/update, yt-dlp version check/update and JavaScript runtime detection.
- Remembers last-used settings.

## Requirements

- macOS or Windows (Linux should mostly work but is not officially tested)
- Python 3.10+ (tested with 3.12 and 3.14)
- `ffmpeg`/`ffprobe` for audio extraction, metadata embedding and some video merges
  - The app can download a managed copy:
    - macOS: `~/Library/Application Support/yt-dlp-gui/bin/`
    - Windows: `%LOCALAPPDATA%\yt-dlp-gui\bin\`
- A JavaScript runtime for current YouTube extraction (`node`, `deno`, `bun` or `quickjs` on PATH – auto-detected)

## Development setup

```bash
git clone <repo-url> yt-dlp-gui
cd yt-dlp-gui
python3 -m venv .venv

# macOS / Linux
source .venv/bin/activate
# Windows (PowerShell)
# .venv\Scripts\Activate.ps1

pip install -U pip
pip install -e ".[dev]"
```

## Run

```bash
python -m yt_dlp_gui
# or
yt-dlp-gui
```

## Tests and lint

```bash
python -m unittest discover -s tests -p 'test_*.py' -v
ruff check src tests scripts
```

## Build desktop apps

**macOS**

```bash
./scripts/build_macos.sh            # -> dist/yt-dlp-gui.app (ad-hoc signed)
MAKE_DMG=1 ./scripts/build_macos.sh # also creates dist/yt-dlp-gui.dmg
```

**Windows** (PowerShell)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
# -> dist\yt-dlp-gui\yt-dlp-gui.exe
```

The icon is generated from `assets/icon-1024.png` (redraw with
`QT_QPA_PLATFORM=offscreen python scripts/make_icon.py`) and converted to
`assets/icon.icns` by `scripts/make_icns.sh`.

> Distribution to other machines needs proper codesigning/notarization; the build
> script only does an ad-hoc signature for local use.

Tagged releases (`v*`) are built automatically by `.github/workflows/release.yml`
and attached to the GitHub Release as a macOS DMG and a Windows ZIP.

## Data locations

- App data (macOS): `~/Library/Application Support/yt-dlp-gui/`
- App data (Windows): `%LOCALAPPDATA%\yt-dlp-gui\`
  - `queue.json` – pending/finished queue items
  - `history.json` – completed downloads
  - `presets.json` – user presets
  - `bin/` – managed `ffmpeg`/`ffprobe`
- Settings: stored via Qt `QSettings`.

## Project layout

```text
src/yt_dlp_gui/
  app.py                 # QApplication bootstrap
  ui/
    main_window.py       # main window: queue, options, history
    settings_dialog.py   # dependency settings / ffmpeg install
    probe.py             # source-audio bitrate probe
    ffmpeg_install.py    # ffmpeg install worker
  core/
    options.py           # yt-dlp option building
    downloader.py        # download worker (Qt signals)
    queue.py             # queue model + persistence
    history.py           # history store
    presets.py           # preset store
    settings.py          # QSettings helpers
    binaries.py          # ffmpeg detection/install
    paths.py             # app data paths
packaging/               # PyInstaller entry point + spec
scripts/                 # icon and macOS build scripts
tests/                   # unittest suite
```

## Troubleshooting

- **`CERTIFICATE_VERIFY_FAILED`** – the app uses `certifi`'s CA bundle (and sets `SSL_CERT_FILE`/`REQUESTS_CA_BUNDLE`). Make sure `certifi` is installed (`pip install -e .`).
- **YouTube 403 / missing formats** – install a JavaScript runtime (Node is auto-detected) and keep `yt-dlp` up to date.
- **Audio downloads do nothing** – ffmpeg is required. Open **Settings...** and install the managed copy.
- **`ffmpeg` quarantined by macOS** – the app removes the quarantine attribute on install; if it still fails, run `xattr -dr com.apple.quarantine ~/Library/Application\ Support/yt-dlp-gui/bin/ffmpeg`.
- **Windows: ffmpeg not found** – open **Settings...** and use *Download / Update FFmpeg*; it fetches a static build from [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds).

## License

MIT – see [LICENSE](LICENSE).
