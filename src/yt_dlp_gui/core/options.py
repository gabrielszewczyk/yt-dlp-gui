from __future__ import annotations

import os
import shutil
import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass
class DownloadRequest:
    url: str
    output_dir: str
    mode: str  # "video" | "audio"
    quality: str  # "Best" | "1080p" | "720p" | "Best" (audio)
    ffmpeg_location: str | None = None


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

    # 3) If a default verify location exists, let ssl use it (no override).
    try:
        ctx = ssl.create_default_context()
        paths = ctx.get_ca_certs()  # may be empty but call is safe
        # If the environment already has default verify paths configured, don't force a cafile.
        # We can't easily detect paths directly; fall back to None.
        _ = paths
    except Exception:
        pass
    return None


def _detect_js_runtimes() -> dict[str, dict[str, Any]]:
    """Detect a local JS runtime and enable yt-dlp's EJS support.

    YouTube extraction/download without a JS runtime is deprecated and can produce
    403s / missing formats on current yt-dlp.
    """
    # Node is enabled by path and supports current YouTube challenge solvers.
    node_path = shutil.which("node")
    if node_path:
        return {"node": {}}
    # deno is yt-dlp's default, but only useful when actually installed.
    if shutil.which("deno"):
        return {"deno": {}}
    if shutil.which("bun"):
        return {"bun": {}}
    if shutil.which("qjs"):
        return {"quickjs": {}}
    return {}


def build_ydl_options(
    req: DownloadRequest,
    *,
    progress_hook: Callable[[dict[str, Any]], None] | None = None,
    log_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    out_dir = Path(req.output_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    outtmpl = str(out_dir / "%(title).200s [%(id)s].%(ext)s")

    postprocessors: list[dict[str, Any]] = []
    merge_output_format: str | None = None

    if req.mode == "audio":
        fmt = "ba/b"
        postprocessors.append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "m4a",
                "preferredquality": "0",
            }
        )
    else:
        q = (req.quality or "Best").strip().lower()
        if q == "1080p":
            fmt = "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b"
        elif q == "720p":
            fmt = "bv*[height<=720]+ba/b[height<=720]/bv*+ba/b"
        else:
            fmt = "bv*+ba/b"
        merge_output_format = "mp4"

    opts: dict[str, Any] = {
        "outtmpl": {"default": outtmpl},
        "format": fmt,
        "noplaylist": True,  # v1 scope: single item
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "overwrites": False,
        "windowsfilenames": True,  # safe filenames cross-platform
        "retries": 3,
        "socket_timeout": 30,
    }

    # Fix common macOS Python SSL CA issues (CERTIFICATE_VERIFY_FAILED).
    cafile = _default_ca_bundle()
    if cafile:
        # Internal marker consumed by the worker to set SSL env vars for this process.
        opts["_ca_bundle"] = cafile

    # YouTube now needs a JS runtime + downloadable EJS challenge solver to avoid
    # missing formats and 403s. Enable only runtimes that are actually installed.
    runtimes = _detect_js_runtimes()
    if runtimes:
        opts["js_runtimes"] = runtimes
        # Allow yt-dlp to fetch the challenge solver script when needed.
        opts["remote_components"] = ["ejs:github"]
    if progress_hook is not None:
        opts["progress_hooks"] = [progress_hook]
    if postprocessors:
        opts["postprocessors"] = postprocessors
    if merge_output_format:
        opts["merge_output_format"] = merge_output_format
    if req.ffmpeg_location:
        opts["ffmpeg_location"] = req.ffmpeg_location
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
