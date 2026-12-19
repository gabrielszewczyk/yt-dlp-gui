from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .paths import data_file

# Presets are snapshots of the output/download options (no URL and no output dir).
BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "Best video (MP4)": {
        "mode": "video",
        "quality": "Best",
        "video_container": "mp4",
        "filename_preset": "Title [ID]",
    },
    "Video 1080p (H.264)": {
        "mode": "video",
        "quality": "1080p",
        "video_codec": "h264",
        "video_container": "mp4",
    },
    "Audio (M4A best)": {
        "mode": "audio",
        "audio_container": "m4a",
        "audio_quality": "Best",
    },
    "Audio (MP3 320)": {
        "mode": "audio",
        "audio_container": "mp3",
        "audio_quality": "320",
    },
    "Audio (WAV)": {
        "mode": "audio",
        "audio_container": "wav",
        "audio_quality": "Best",
    },
}


class PresetStore:
    """Built-in and user presets, persisted as JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_file("presets.json")
        self.user_presets: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            self.user_presets = {}
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.user_presets = {}
            return
        presets: dict[str, dict[str, Any]] = {}
        if isinstance(data, dict):
            for name, options in data.items():
                if isinstance(name, str) and isinstance(options, dict):
                    presets[name] = options
        self.user_presets = presets

    def save(self) -> None:
        self.path.write_text(
            json.dumps(self.user_presets, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def all(self) -> dict[str, dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = dict(BUILTIN_PRESETS)
        for name, options in self.user_presets.items():
            # A user preset may intentionally shadow a built-in name.
            merged[name] = options
        return merged

    def names(self) -> list[str]:
        return list(self.all().keys())

    def is_builtin(self, name: str) -> bool:
        return name in BUILTIN_PRESETS

    def get(self, name: str) -> dict[str, Any] | None:
        return self.all().get(name)

    def save_preset(self, name: str, options: dict[str, Any]) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Preset name cannot be empty")
        self.user_presets[name] = dict(options)
        self.save()

    def delete(self, name: str) -> bool:
        if name not in self.user_presets:
            return False
        del self.user_presets[name]
        self.save()
        return True
