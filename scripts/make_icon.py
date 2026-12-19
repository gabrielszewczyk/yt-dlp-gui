"""Draw the app icon programmatically (fallback when image generation is unavailable).

Usage:
    QT_QPA_PLATFORM=offscreen python scripts/make_icon.py [output.png]
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)


def draw_icon(size: int = 1024) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)

    # Rounded-square background with a blue -> teal gradient (macOS icon style).
    margin = size * 0.06
    rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    radius = rect.width() * 0.22
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor("#1d4ed8"))
    gradient.setColorAt(1.0, QColor("#0e9f9a"))

    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.fillPath(path, gradient)

    # Soft top highlight.
    highlight = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.center().y()))
    highlight.setColorAt(0.0, QColor(255, 255, 255, 60))
    highlight.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillPath(path, highlight)

    cx = size / 2
    stroke = max(2, int(size * 0.055))
    pen = QPen(QColor("white"), stroke, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)

    # Download stem.
    stem_top = size * 0.30
    stem_bottom = size * 0.55
    p.drawLine(QPointF(cx, stem_top), QPointF(cx, stem_bottom))

    # Arrow head.
    head_w = size * 0.16
    head_top = size * 0.45
    head_tip = size * 0.66
    arrow = QPolygonF(
        [
            QPointF(cx - head_w, head_top),
            QPointF(cx + head_w, head_top),
            QPointF(cx, head_tip),
        ]
    )
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("white"))
    p.drawPolygon(arrow)

    # Tray.
    p.setPen(pen)
    tray_y = size * 0.75
    tray_w = size * 0.18
    p.drawLine(QPointF(cx - tray_w, tray_y), QPointF(cx + tray_w, tray_y))

    p.end()
    return img


def main() -> int:
    app = QGuiApplication(sys.argv)  # noqa: F841 (required for painting)
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("assets/icon-1024.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    draw_icon(1024).save(str(out))
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
