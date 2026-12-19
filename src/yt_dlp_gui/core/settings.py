from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings

from .options import DEFAULT_FILENAME_TEMPLATE

DEFAULT_MODE = "video"  # "video" | "audio"
DEFAULT_QUALITY = "Best"


@dataclass
class AppSettings:
    download_dir: str
    mode: str = DEFAULT_MODE
    quality: str = DEFAULT_QUALITY
    filename_preset: str = "Title [ID]"
    filename_template: str = DEFAULT_FILENAME_TEMPLATE
    video_container: str = "auto"
    audio_container: str = "m4a"
    audio_quality: str = "Best"
    keep_original: bool = False
    video_codec: str = "auto"
    embed_metadata: bool = False
    last_preset: str = ""


def _default_download_dir() -> str:
    return str(Path.home() / "Downloads")


def load_settings() -> AppSettings:
    s = QSettings()
    download_dir = s.value("download_dir", _default_download_dir(), type=str) or _default_download_dir()
    mode = s.value("mode", DEFAULT_MODE, type=str) or DEFAULT_MODE
    quality = s.value("quality", DEFAULT_QUALITY, type=str) or DEFAULT_QUALITY
    if mode not in {"video", "audio"}:
        mode = DEFAULT_MODE
    return AppSettings(
        download_dir=download_dir,
        mode=mode,
        quality=quality,
        filename_preset=s.value("filename_preset", "Title [ID]", type=str) or "Title [ID]",
        filename_template=s.value("filename_template", DEFAULT_FILENAME_TEMPLATE, type=str)
        or DEFAULT_FILENAME_TEMPLATE,
        video_container=s.value("video_container", "auto", type=str) or "auto",
        audio_container=s.value("audio_container", "m4a", type=str) or "m4a",
        audio_quality=s.value("audio_quality", "Best", type=str) or "Best",
        keep_original=s.value("keep_original", False, type=bool),
        video_codec=s.value("video_codec", "auto", type=str) or "auto",
        embed_metadata=s.value("embed_metadata", False, type=bool),
        last_preset=s.value("last_preset", "", type=str) or "",
    )


def save_settings(settings: AppSettings) -> None:
    s = QSettings()
    s.setValue("download_dir", settings.download_dir)
    s.setValue("mode", settings.mode)
    s.setValue("quality", settings.quality)
    s.setValue("filename_preset", settings.filename_preset)
    s.setValue("filename_template", settings.filename_template)
    s.setValue("video_container", settings.video_container)
    s.setValue("audio_container", settings.audio_container)
    s.setValue("audio_quality", settings.audio_quality)
    s.setValue("keep_original", settings.keep_original)
    s.setValue("video_codec", settings.video_codec)
    s.setValue("embed_metadata", settings.embed_metadata)
    s.setValue("last_preset", settings.last_preset)
