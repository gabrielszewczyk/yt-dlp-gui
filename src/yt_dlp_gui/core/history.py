from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import data_file


@dataclass
class HistoryEntry:
    title: str
    path: str
    url: str = ""
    mode: str = "video"
    status: str = "done"
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "path": self.path,
            "url": self.url,
            "mode": self.mode,
            "status": self.status,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HistoryEntry:
        return cls(
            title=str(data.get("title") or ""),
            path=str(data.get("path") or ""),
            url=str(data.get("url") or ""),
            mode=str(data.get("mode") or "video"),
            status=str(data.get("status") or "done"),
            timestamp=float(data.get("timestamp") or time.time()),
        )


class HistoryStore:
    """Completed downloads, newest first, persisted as JSON."""

    def __init__(self, path: Path | None = None, max_entries: int = 200) -> None:
        self.path = path or data_file("history.json")
        self.max_entries = max_entries
        self.entries: list[HistoryEntry] = []
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            self.entries = []
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.entries = []
            return
        entries: list[HistoryEntry] = []
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    entries.append(HistoryEntry.from_dict(item))
        self.entries = entries[: self.max_entries]

    def save(self) -> None:
        self.path.write_text(
            json.dumps([e.to_dict() for e in self.entries], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def add(self, entry: HistoryEntry) -> None:
        self.entries.insert(0, entry)
        del self.entries[self.max_entries :]
        self.save()

    def clear(self) -> None:
        self.entries = []
        self.save()
