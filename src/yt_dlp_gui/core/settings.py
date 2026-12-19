from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings


DEFAULT_MODE = "video"  # "video" | "audio"
DEFAULT_QUALITY = "Best"


@dataclass
class AppSettings:
    download_dir: str
    mode: str = DEFAULT_MODE
    quality: str = DEFAULT_QUALITY


def _default_download_dir() -> str:
    return str(Path.home() / "Downloads")


def load_settings() -> AppSettings:
    s = QSettings()
    download_dir = s.value("download_dir", _default_download_dir(), type=str) or _default_download_dir()
    mode = s.value("mode", DEFAULT_MODE, type=str) or DEFAULT_MODE
    quality = s.value("quality", DEFAULT_QUALITY, type=str) or DEFAULT_QUALITY
    if mode not in {"video", "audio"}:
        mode = DEFAULT_MODE
    return AppSettings(download_dir=download_dir, mode=mode, quality=quality)


def save_settings(settings: AppSettings) -> None:
    s = QSettings()
    s.setValue("download_dir", settings.download_dir)
    s.setValue("mode", settings.mode)
    s.setValue("quality", settings.quality)
