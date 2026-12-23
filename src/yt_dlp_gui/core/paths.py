from __future__ import annotations

import os
import platform
from pathlib import Path

APP_DIR_NAME = "yt-dlp-gui"


def app_support_dir() -> Path:
    """Per-user application data directory (macOS and Windows aware)."""
    home = Path.home()
    system = platform.system()
    if system == "Darwin":
        return home / "Library" / "Application Support" / APP_DIR_NAME
    if system == "Windows":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else home / "AppData" / "Local") / APP_DIR_NAME
    return home / f".{APP_DIR_NAME}"


def data_file(name: str) -> Path:
    d = app_support_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / name
