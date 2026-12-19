#!/usr/bin/env bash
# Build dist/yt-dlp-gui.app (macOS) with PyInstaller, then ad-hoc sign it.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
  PYTHON="$(command -v python3)"
fi

if [ -f "$ROOT/assets/icon-1024.png" ]; then
  bash "$ROOT/scripts/make_icns.sh"
fi

"$PYTHON" -m PyInstaller --noconfirm --clean packaging/yt-dlp-gui.spec

APP="$ROOT/dist/yt-dlp-gui.app"
if [ -d "$APP" ]; then
  # Ad-hoc signature: enough to run locally, not for distribution.
  codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
  echo "Built: $APP"
else
  echo "Build finished, but $APP was not found." >&2
  exit 1
fi

if [ "${MAKE_DMG:-0}" = "1" ]; then
  hdiutil create -volname "yt-dlp GUI" -srcfolder "$APP" -ov -format UDZO "$ROOT/dist/yt-dlp-gui.dmg"
  echo "DMG: $ROOT/dist/yt-dlp-gui.dmg"
fi
