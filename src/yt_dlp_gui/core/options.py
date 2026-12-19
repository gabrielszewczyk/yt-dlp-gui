from __future__ import annotations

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
