#!/usr/bin/env bash
# Turn a square PNG into assets/icon.icns using the macOS toolchain.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${1:-$ROOT/assets/icon-1024.png}"

if [ ! -f "$SRC" ]; then
  echo "Icon source not found: $SRC" >&2
  exit 1
fi
if ! command -v iconutil >/dev/null 2>&1; then
  echo "iconutil not found (this script requires macOS)." >&2
  exit 1
fi

ICONSET="$ROOT/build/yt-dlp-gui.iconset"
rm -rf "$ICONSET"
mkdir -p "$ICONSET"

for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$SRC" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  sips -z "$double" "$double" "$SRC" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done

mkdir -p "$ROOT/assets"
iconutil -c icns "$ICONSET" -o "$ROOT/assets/icon.icns"
echo "Wrote $ROOT/assets/icon.icns"
