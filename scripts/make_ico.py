"""Generate a multi-size Windows .ico from the app PNG.

Usage:
    python scripts/make_ico.py [source.png] [output.ico]

The ICO entries are PNG-compressed (supported by Windows Vista and later), so
no extra imaging dependency is needed beyond PySide6.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError("Could not encode PNG")
    buffer.close()
    return bytes(data)


def build_ico(source: Path, sizes: tuple[int, ...] = SIZES) -> bytes:
    image = QImage(str(source))
    if image.isNull():
        raise RuntimeError(f"Could not read image: {source}")

    entries: list[tuple[int, bytes]] = []
    for size in sizes:
        scaled = image.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        entries.append((size, png_bytes(scaled)))

    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = len(header) + 16 * len(entries)
    directory = b""
    payload = b""
    for size, data in entries:
        width = 0 if size >= 256 else size
        height = 0 if size >= 256 else size
        directory += struct.pack("<BBBBHHII", width, height, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        payload += data
    return header + directory + payload


def main() -> int:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("assets/icon-1024.png")
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("assets/icon.ico")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(build_ico(source))
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
