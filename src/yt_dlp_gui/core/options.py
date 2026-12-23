from __future__ import annotations

import os
import shutil
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_FILENAME_TEMPLATE = "%(title).200s [%(id)s].%(ext)s"

# Preset output filename templates shown in the UI.
# Entries containing "/" sort downloads into subfolders (yt-dlp creates them).
FILENAME_PRESETS: dict[str, str] = {
    "Title [ID]": DEFAULT_FILENAME_TEMPLATE,
    "Title": "%(title).200s.%(ext)s",
    "Title [ID] [date]": "%(title).200s [%(id)s] [%(upload_date)s].%(ext)s",
    "Channel - Title [ID]": "%(channel,uploader).100s - %(title).200s [%(id)s].%(ext)s",
    "Channel / Title [ID]": "%(channel,uploader).100s/%(title).200s [%(id)s].%(ext)s",
    "Date / Title [ID]": "%(upload_date>%Y-%m-%d)s/%(title).200s [%(id)s].%(ext)s",
    "Playlist / Title [ID]": (
        "%(playlist_title,playlist_id,channel).100s/"
        "%(playlist_index&{} - |)s%(title).200s [%(id)s].%(ext)s"
    ),
}

# Folder templates sort files into subfolders below the chosen output directory.
FOLDER_PRESETS: dict[str, str] = {
    "None": "",
    "Channel": "%(channel,uploader).100s",
    "Channel / Year": "%(channel,uploader).100s/%(upload_date>%Y)s",
    "Playlist": "%(playlist_title,playlist_id,channel).100s",
    "Date": "%(upload_date>%Y-%m-%d)s",
}

VIDEO_CONTAINERS = ("auto", "mp4", "mkv", "webm", "mov")
VIDEO_QUALITIES = ("Best", "2160p", "1440p", "1080p", "720p", "480p", "360p")
VIDEO_CODECS = ("auto", "h264", "h265", "vp9", "av1")
# Regexes matched against yt-dlp's vcodec field.
VIDEO_CODEC_FILTERS: dict[str, str] = {
    "h264": r"^(avc1|h264)",
    "h265": r"^(hvc1|hev1|h265|hevc)",
    "vp9": r"^(vp0?9)",
    "av1": r"^av01",
}

AUDIO_CONTAINERS = ("m4a", "mp3", "opus", "flac", "wav", "aac", "alac", "vorbis", "best")
AUDIO_QUALITIES = ("Best", "128", "192", "320")

# Browser cookie sources supported by yt-dlp (empty = don't read cookies).
BROWSERS = ("", "safari", "chrome", "firefox", "edge", "brave", "chromium", "opera", "vivaldi")

SPONSORBLOCK_CATEGORIES = (
    "sponsor",
    "intro",
    "outro",
    "selfpromo",
    "preview",
    "filler",
    "interaction",
    "music_offtopic",
)
SPONSORBLOCK_ACTIONS = ("remove", "mark")


@dataclass
class DownloadRequest:
    url: str
    output_dir: str
    mode: str  # "video" | "audio"
    quality: str  # "Best" | "1080p" | "720p" | "Best" (audio)
    ffmpeg_location: str | None = None
    # Output file options
    filename_template: str = DEFAULT_FILENAME_TEMPLATE
    container: str = "auto"  # video: auto|mp4|mkv|webm ; audio: m4a|mp3|opus|flac|best
    audio_quality: str = "Best"  # "Best" | "128" | "192" | "320" (kbps)
    keep_original: bool = False  # audio mode: keep the original downloaded file
    scope: str = "single"  # single|playlist|channel
    playlist_items: str | None = None  # yt-dlp playlist range, e.g. "1-10"
    channel_max_videos: int = 0  # 0 = all (channel scope)
    channel_date_from: str = ""  # YYYY-MM-DD (channel scope)
    channel_date_to: str = ""  # YYYY-MM-DD (channel scope)
    download_archive: bool = False
    download_archive_path: str = ""
    lazy_playlist: bool = True
    video_codec: str = "auto"  # auto|h264|h265|vp9|av1
    embed_metadata: bool = False  # embed title/artist/etc. into the file (needs ffmpeg)
    embed_chapters: bool = False  # write chapters into the file (needs ffmpeg)
    split_chapters: bool = False  # split the video into one file per chapter
    metadata_title: str = ""  # optional overrides ("auto" when empty)
    metadata_artist: str = ""
    metadata_album: str = ""
    # Save location / naming
    folder_template: str = ""  # optional subfolders, e.g. "%(uploader)s/%(upload_date>%Y)s"
    # Extras
    write_subs: bool = False  # save subtitle files next to the media
    embed_subs: bool = False  # mux subtitles into the media container
    sub_langs: str = "en"  # comma separated, or "all"
    sub_auto: bool = True  # include auto-generated subtitles
    embed_thumbnail: bool = False
    sponsorblock: bool = False
    sponsorblock_categories: str = "sponsor"  # comma separated
    sponsorblock_action: str = "remove"  # remove|mark
    # Network
    cookies_from_browser: str = ""  # "", safari, chrome, firefox, edge, brave, ...
    cookies_profile: str = ""
    cookies_file: str = ""
    proxy: str = ""
    rate_limit: str = ""  # e.g. "2M" or bytes/sec


def video_format_selector(quality: str, codec: str) -> str:
    """Build a yt-dlp format selector from a height cap and a codec preference."""
    filters = ""
    q = (quality or "Best").strip().lower()
    if q.endswith("p") and q[:-1].isdigit():
        filters += f"[height<={int(q[:-1])}]"
    pattern = VIDEO_CODEC_FILTERS.get((codec or "auto").strip().lower())
    if pattern:
        filters += f"[vcodec~='{pattern}']"
    if not filters:
        return "bv*+ba/b"
    # Prefer the requested height/codec, then fall back to any best stream.
    return f"bv*{filters}+ba/b{filters}/bv*+ba/b"


def build_outtmpl(req: DownloadRequest) -> str:
    """Build the yt-dlp output template path from the request."""
    template = (req.filename_template or "").strip() or DEFAULT_FILENAME_TEMPLATE
    if "%(ext)" not in template:
        template = f"{template}.%(ext)s"
    base = Path(req.output_dir).expanduser()
    folder = (req.folder_template or "").strip().lstrip("/\\")
    if folder:
        base = base / folder
    return str(base / template)


def normalize_date_filter(value: str) -> str:
    """Normalize YYYY-MM-DD / YYYY/MM/DD to yt-dlp's YYYYMMDD ('' when invalid)."""
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if len(digits) == 8:
        return digits
    return ""


def parse_rate_limit(value: str) -> int | None:
    """Parse a rate limit such as '500K'/'2M' into bytes per second."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        pass
    try:
        from yt_dlp.utils import parse_bytes

        return parse_bytes(value)
    except Exception:
        return None


def _default_ca_bundle() -> str | None:
    """Return a usable CA bundle path for SSL verification.

    macOS python.org/framework builds often lack system cert config, which causes
    yt-dlp HTTPS fetches to fail with CERTIFICATE_VERIFY_FAILED.
    """
    # 1) certifi (best when available)
    try:
        import certifi  # type: ignore

        cafile = certifi.where()
        if cafile and Path(cafile).is_file():
            return cafile
    except Exception:
        pass

    # 2) Common system locations (macOS/homebrew/Linux)
    for candidate in (
        "/etc/ssl/cert.pem",
        "/private/etc/ssl/cert.pem",
        "/opt/homebrew/etc/openssl@3/cert.pem",
        "/usr/local/etc/openssl@3/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
    ):
        if Path(candidate).is_file():
            return candidate

    # 3) Let ssl use its defaults when we cannot find an explicit bundle.
    try:
        ssl.create_default_context()
    except Exception:
        pass
    return None


def detect_js_runtimes() -> dict[str, dict[str, Any]]:
    """Detect a local JS runtime and enable yt-dlp's EJS support.

    YouTube extraction/download without a JS runtime is deprecated and can produce
    403s / missing formats on current yt-dlp.
    """
    # Node is enabled by path and supports current YouTube challenge solvers.
    if shutil.which("node"):
        return {"node": {}}
    # deno is yt-dlp's default, but only useful when actually installed.
    if shutil.which("deno"):
        return {"deno": {}}
    if shutil.which("bun"):
        return {"bun": {}}
    if shutil.which("qjs"):
        return {"quickjs": {}}
    return {}


def base_network_options() -> dict[str, Any]:
    """SSL/JS-runtime options shared by downloads and lightweight metadata probes."""
    opts: dict[str, Any] = {}
    cafile = _default_ca_bundle()
    if cafile:
        # Internal marker consumed by workers to set SSL env vars for this process.
        opts["_ca_bundle"] = cafile

    runtimes = detect_js_runtimes()
    if runtimes:
        opts["js_runtimes"] = runtimes
        # Allow yt-dlp to fetch the EJS challenge solver script when needed.
        opts["remote_components"] = ["ejs:github"]
    return opts


@contextmanager
def ssl_cert_env(opts: dict[str, Any]) -> Iterator[None]:
    """Expose the chosen CA bundle through the env vars Python SSL stacks read."""
    cafile = opts.get("_ca_bundle")
    if not isinstance(cafile, str):
        yield
        return
    old: dict[str, str | None] = {}
    try:
        for key in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
            old[key] = os.environ.get(key)
            os.environ[key] = cafile
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def build_ydl_options(
    req: DownloadRequest,
    *,
    progress_hook: Callable[[dict[str, Any]], None] | None = None,
    log_hook: Callable[[str], None] | None = None,
    file_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    out_dir = Path(req.output_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    outtmpl = build_outtmpl(req)

    postprocessors: list[dict[str, Any]] = []
    merge_output_format: str | None = None

    if req.mode == "audio":
        fmt = "ba/b"
        codec = (req.container or "m4a").strip().lower()
        if codec not in AUDIO_CONTAINERS:
            codec = "m4a"
        if codec != "best":
            quality = (req.audio_quality or "Best").strip()
            preferred_quality = "0" if quality.lower() == "best" else quality
            postprocessors.append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": codec,
                    "preferredquality": preferred_quality,
                }
            )
    else:
        fmt = video_format_selector(req.quality, req.video_codec)
        container = (req.container or "auto").strip().lower()
        if container not in VIDEO_CONTAINERS:
            container = "auto"
        merge_output_format = "mp4" if container == "auto" else container

    opts: dict[str, Any] = {
        "outtmpl": {"default": outtmpl},
        "format": fmt,
        "noplaylist": (req.scope or "single") == "single",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "overwrites": False,
        "windowsfilenames": True,  # safe filenames cross-platform
        "retries": 3,
        "socket_timeout": 30,
    }

    # --- Subtitles ---------------------------------------------------
    if req.write_subs or req.embed_subs:
        langs = [x.strip() for x in (req.sub_langs or "").replace(" ", ",").split(",") if x.strip()] or ["en"]
        opts["writesubtitles"] = True
        opts["writeautomaticsub"] = bool(req.sub_auto)
        opts["subtitleslangs"] = langs
        opts["subtitlesformat"] = "srt/best"
    if req.embed_subs:
        postprocessors.append({"key": "FFmpegEmbedSubtitle", "already_have_subtitle": bool(req.write_subs)})

    # --- SponsorBlock (before metadata so chapters reflect the final file)
    sb_categories = {c.strip() for c in (req.sponsorblock_categories or "").split(",") if c.strip()}
    if req.sponsorblock and sb_categories:
        postprocessors.append({"key": "SponsorBlock", "categories": sb_categories, "when": "after_filter"})
        postprocessors.append(
            {
                "key": "ModifyChapters",
                "remove_sponsor_segments": sb_categories if req.sponsorblock_action == "remove" else set(),
                "sponsorblock_chapter_title": "SponsorBlock: %(category)s",
            }
        )

    # --- Metadata / chapters (after any extraction/merge/chapter edits)
    if req.embed_metadata or req.embed_chapters:
        postprocessors.append(
            {
                "key": "FFmpegMetadata",
                "add_metadata": bool(req.embed_metadata),
                "add_chapters": bool(req.embed_chapters),
            }
        )
    if req.split_chapters:
        postprocessors.append({"key": "FFmpegSplitChapters"})

    # --- Thumbnail ----------------------------------------------------
    if req.embed_thumbnail:
        opts["writethumbnail"] = True
        postprocessors.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})

    has_extract_audio = any(pp.get("key") == "FFmpegExtractAudio" for pp in postprocessors)
    if req.mode == "audio" and req.keep_original and has_extract_audio:
        opts["keepvideo"] = True

    # SSL CA bundle + JS runtime (needed by current YouTube extraction).
    opts.update(base_network_options())

    scope = (req.scope or "single").strip().lower()
    if scope not in {"single", "playlist", "channel"}:
        scope = "single"

    if scope != "single":
        if req.lazy_playlist:
            opts["lazy_playlist"] = True
        items = ""
        if scope == "channel" and int(req.channel_max_videos or 0) > 0:
            items = f"1:{int(req.channel_max_videos)}"
        elif (req.playlist_items or "").strip():
            items = req.playlist_items.strip()
        if items:
            opts["playlist_items"] = items

    if scope == "channel":
        # Keep going when individual videos fail, and tolerate partial downloads.
        opts["ignoreerrors"] = "only_download"

    date_from = normalize_date_filter(req.channel_date_from)
    date_to = normalize_date_filter(req.channel_date_to)
    if scope == "channel" and (date_from or date_to):
        from yt_dlp.utils import DateRange

        opts["daterange"] = DateRange(date_from or None, date_to or None)

    if req.download_archive and req.download_archive_path:
        opts["download_archive"] = req.download_archive_path

    # Network / access options
    if req.cookies_file:
        opts["cookiefile"] = req.cookies_file
    elif req.cookies_from_browser:
        opts["cookiesfrombrowser"] = (
            req.cookies_from_browser.lower(),
            (req.cookies_profile or None),
            None,
            None,
        )
    if req.proxy:
        opts["proxy"] = req.proxy
    rate = parse_rate_limit(req.rate_limit)
    if rate:
        opts["ratelimit"] = rate

    if progress_hook is not None:
        opts["progress_hooks"] = [progress_hook]
    if postprocessors:
        opts["postprocessors"] = postprocessors
    if merge_output_format:
        opts["merge_output_format"] = merge_output_format
    if req.ffmpeg_location:
        opts["ffmpeg_location"] = req.ffmpeg_location
    if file_hook is not None:
        opts["post_hooks"] = [file_hook]
    if log_hook is not None:
        opts["logger"] = _YdlLogger(log_hook)
    return opts


class _YdlLogger:
    def __init__(self, emit: Callable[[str], None]) -> None:
        self._emit = emit

    def debug(self, msg: str) -> None:
        # ignore verbose debug
        return

    def warning(self, msg: str) -> None:
        self._emit(f"Warning: {msg}")

    def error(self, msg: str) -> None:
        self._emit(f"Error: {msg}")
