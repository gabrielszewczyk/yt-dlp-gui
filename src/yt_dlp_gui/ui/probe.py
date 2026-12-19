from __future__ import annotations

from typing import Any

import yt_dlp
from PySide6.QtCore import QObject, Signal, Slot

from ..core.options import base_network_options, ssl_cert_env


class ProbeWorker(QObject):
    """Lightweight metadata probe used to show source audio bitrate hints."""

    result = Signal(dict)
    error = Signal(str)
    finished = Signal()

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    @Slot()
    def run(self) -> None:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
        }
        opts.update(base_network_options())
        try:
            with ssl_cert_env(opts):
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(self.url, download=False)

            if info.get("_type") == "playlist" and info.get("entries"):
                try:
                    info = next(iter(info["entries"])) or info
                except StopIteration:
                    pass

            formats = info.get("formats") or []
            audio = [f for f in formats if f.get("acodec") not in (None, "none") and f.get("abr")]
            max_abr = max((f.get("abr") or 0) for f in audio) if audio else None
            best = max(audio, key=lambda f: f.get("abr") or 0) if audio else {}
            self.result.emit(
                {
                    "url": self.url,
                    "title": info.get("title") or "",
                    "max_abr": float(max_abr) if max_abr else None,
                    "codec": best.get("acodec") or "",
                    "is_live": bool(info.get("is_live")),
                }
            )
        except Exception as e:  # network/extractor failures are non-fatal for the UI
            self.error.emit(f"{type(e).__name__}: {e}")
        finally:
            self.finished.emit()
