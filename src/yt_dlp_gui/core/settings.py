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
    folder_template: str = ""
    ask_folder: bool = False
    scope: str = "single"
    channel_max_videos: int = 0
    channel_date_from: str = ""
    channel_date_to: str = ""
    download_archive: bool = False
    lazy_playlist: bool = True
    video_container: str = "auto"
    audio_container: str = "m4a"
    audio_quality: str = "Best"
    keep_original: bool = False
    video_codec: str = "auto"
    embed_metadata: bool = False
    embed_chapters: bool = False
    split_chapters: bool = False
    metadata_title: str = ""
    metadata_artist: str = ""
    metadata_album: str = ""
    write_subs: bool = False
    embed_subs: bool = False
    sub_langs: str = "en"
    sub_auto: bool = True
    embed_thumbnail: bool = False
    sponsorblock: bool = False
    sponsorblock_categories: str = "sponsor"
    sponsorblock_action: str = "remove"
    cookies_from_browser: str = ""
    cookies_profile: str = ""
    cookies_file: str = ""
    proxy: str = ""
    rate_limit: str = ""
    download_dir_video: str = ""
    download_dir_audio: str = ""
    parallel_downloads: int = 1
    last_preset: str = ""


def _default_download_dir() -> str:
    return str(Path.home() / "Downloads")


def load_settings() -> AppSettings:
    s = QSettings()

    def text(key: str, default: str) -> str:
        value = s.value(key, default, type=str)
        return value if value not in (None, "") else default

    def flag(key: str, default: bool) -> bool:
        return s.value(key, default, type=bool)

    download_dir = text("download_dir", _default_download_dir())
    mode = text("mode", DEFAULT_MODE)
    if mode not in {"video", "audio"}:
        mode = DEFAULT_MODE
    return AppSettings(
        download_dir=download_dir,
        mode=mode,
        quality=text("quality", DEFAULT_QUALITY),
        filename_preset=text("filename_preset", "Title [ID]"),
        filename_template=text("filename_template", DEFAULT_FILENAME_TEMPLATE),
        folder_template=s.value("folder_template", "", type=str) or "",
        ask_folder=flag("ask_folder", False),
        scope=text("scope", "single"),
        channel_max_videos=int(s.value("channel_max_videos", 0, type=int) or 0),
        channel_date_from=s.value("channel_date_from", "", type=str) or "",
        channel_date_to=s.value("channel_date_to", "", type=str) or "",
        download_archive=flag("download_archive", False),
        lazy_playlist=flag("lazy_playlist", True),
        video_container=text("video_container", "auto"),
        audio_container=text("audio_container", "m4a"),
        audio_quality=text("audio_quality", "Best"),
        keep_original=flag("keep_original", False),
        video_codec=text("video_codec", "auto"),
        embed_metadata=flag("embed_metadata", False),
        embed_chapters=flag("embed_chapters", False),
        split_chapters=flag("split_chapters", False),
        metadata_title=s.value("metadata_title", "", type=str) or "",
        metadata_artist=s.value("metadata_artist", "", type=str) or "",
        metadata_album=s.value("metadata_album", "", type=str) or "",
        write_subs=flag("write_subs", False),
        embed_subs=flag("embed_subs", False),
        sub_langs=text("sub_langs", "en"),
        sub_auto=flag("sub_auto", True),
        embed_thumbnail=flag("embed_thumbnail", False),
        sponsorblock=flag("sponsorblock", False),
        sponsorblock_categories=text("sponsorblock_categories", "sponsor"),
        sponsorblock_action=text("sponsorblock_action", "remove"),
        cookies_from_browser=s.value("cookies_from_browser", "", type=str) or "",
        cookies_profile=s.value("cookies_profile", "", type=str) or "",
        cookies_file=s.value("cookies_file", "", type=str) or "",
        proxy=s.value("proxy", "", type=str) or "",
        rate_limit=s.value("rate_limit", "", type=str) or "",
        download_dir_video=s.value("download_dir_video", "", type=str) or "",
        download_dir_audio=s.value("download_dir_audio", "", type=str) or "",
        parallel_downloads=int(s.value("parallel_downloads", 1, type=int) or 1),
        last_preset=s.value("last_preset", "", type=str) or "",
    )


def save_settings(settings: AppSettings) -> None:
    s = QSettings()
    for key in (
        "download_dir",
        "mode",
        "quality",
        "filename_preset",
        "filename_template",
        "folder_template",
        "scope",
        "channel_date_from",
        "channel_date_to",
        "video_container",
        "audio_container",
        "audio_quality",
        "video_codec",
        "metadata_title",
        "metadata_artist",
        "metadata_album",
        "sub_langs",
        "sponsorblock_categories",
        "sponsorblock_action",
        "cookies_from_browser",
        "cookies_profile",
        "cookies_file",
        "proxy",
        "rate_limit",
        "download_dir_video",
        "download_dir_audio",
        "last_preset",
    ):
        s.setValue(key, getattr(settings, key))
    s.setValue("parallel_downloads", settings.parallel_downloads)
    for key in (
        "ask_folder",
        "keep_original",
        "embed_metadata",
        "embed_chapters",
        "split_chapters",
        "write_subs",
        "embed_subs",
        "sub_auto",
        "embed_thumbnail",
        "sponsorblock",
        "download_archive",
        "lazy_playlist",
    ):
        s.setValue(key, getattr(settings, key))
    s.setValue("channel_max_videos", int(settings.channel_max_videos))
