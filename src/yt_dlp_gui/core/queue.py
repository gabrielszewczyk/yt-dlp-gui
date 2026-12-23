from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import data_file

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_ERROR = "error"
STATUS_CANCELLED = "cancelled"

FINISHED_STATUSES = {STATUS_DONE, STATUS_ERROR, STATUS_CANCELLED}


def _optional_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


@dataclass
class QueueItem:
    id: str
    url: str
    options: dict[str, Any]
    status: str = STATUS_PENDING
    title: str = ""
    error: str = ""
    progress: float = 0.0
    playlist_index: int | None = None
    playlist_count: int | None = None
    added_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "options": self.options,
            "status": self.status,
            "title": self.title,
            "error": self.error,
            "progress": self.progress,
            "playlist_index": self.playlist_index,
            "playlist_count": self.playlist_count,
            "added_at": self.added_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QueueItem:
        options = data.get("options")
        if not isinstance(options, dict):
            options = {}
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex),
            url=str(data.get("url") or ""),
            options=options,
            status=str(data.get("status") or STATUS_PENDING),
            title=str(data.get("title") or ""),
            error=str(data.get("error") or ""),
            progress=float(data.get("progress") or 0.0),
            playlist_index=_optional_int(data.get("playlist_index")),
            playlist_count=_optional_int(data.get("playlist_count")),
            added_at=float(data.get("added_at") or time.time()),
        )


class QueueManager:
    """Pure queue logic, independent of Qt.

    Items are downloaded one at a time. Persistence is JSON in the app support dir.
    """

    def __init__(self, items: list[QueueItem] | None = None) -> None:
        self.items: list[QueueItem] = list(items or [])

    # ------------------------------------------------------------------ lookup
    def find(self, item_id: str) -> QueueItem | None:
        for item in self.items:
            if item.id == item_id:
                return item
        return None

    def pending_count(self) -> int:
        return sum(1 for i in self.items if i.status == STATUS_PENDING)

    def is_empty(self) -> bool:
        return not self.items

    # ----------------------------------------------------------------- mutate
    def add(self, url: str, options: dict[str, Any]) -> QueueItem:
        item = QueueItem(id=uuid.uuid4().hex, url=url.strip(), options=dict(options))
        self.items.append(item)
        return item

    def remove(self, item_id: str) -> bool:
        item = self.find(item_id)
        if item is None or item.status == STATUS_RUNNING:
            return False
        self.items.remove(item)
        return True

    def clear_finished(self) -> int:
        before = len(self.items)
        self.items = [i for i in self.items if i.status not in FINISHED_STATUSES]
        return before - len(self.items)

    def next_pending(self) -> QueueItem | None:
        for item in self.items:
            if item.status == STATUS_PENDING:
                item.status = STATUS_RUNNING
                return item
        return None

    def mark_done(self, item_id: str) -> None:
        item = self.find(item_id)
        if item:
            item.status = STATUS_DONE
            item.progress = 100.0
            item.error = ""

    def mark_error(self, item_id: str, error: str) -> None:
        item = self.find(item_id)
        if item:
            item.status = STATUS_ERROR
            item.error = error

    def mark_cancelled(self, item_id: str) -> None:
        item = self.find(item_id)
        if item:
            item.status = STATUS_CANCELLED

    def update_progress(
        self,
        item_id: str,
        progress: float,
        title: str = "",
        playlist_index: int | None = None,
        playlist_count: int | None = None,
    ) -> None:
        item = self.find(item_id)
        if item is None:
            return
        item.progress = max(0.0, min(100.0, float(progress)))
        if title:
            item.title = title
        if playlist_index is not None:
            item.playlist_index = playlist_index
        if playlist_count is not None:
            item.playlist_count = playlist_count

    def retry(self, item_id: str) -> bool:
        """Put a finished item back into the pending state."""
        item = self.find(item_id)
        if item is None or item.status == STATUS_RUNNING:
            return False
        item.status = STATUS_PENDING
        item.progress = 0.0
        item.error = ""
        return True

    def update_options(self, item_id: str, options: dict[str, Any]) -> bool:
        item = self.find(item_id)
        if item is None or item.status == STATUS_RUNNING:
            return False
        item.options = dict(options)
        return True

    def move(self, item_id: str, offset: int) -> bool:
        """Move an item by offset (-1 = up, +1 = down) preserving the rest of the order."""
        item = self.find(item_id)
        if item is None:
            return False
        index = self.items.index(item)
        new_index = index + offset
        if not (0 <= new_index < len(self.items)) or new_index == index:
            return False
        self.items.pop(index)
        self.items.insert(new_index, item)
        return True

    def reset_running(self) -> None:
        """Called on load: a download that was running when the app quit is gone."""
        for item in self.items:
            if item.status == STATUS_RUNNING:
                item.status = STATUS_CANCELLED

    # ------------------------------------------------------------- persistence
    def to_list(self) -> list[dict[str, Any]]:
        return [i.to_dict() for i in self.items]

    @classmethod
    def from_list(cls, data: Any) -> QueueManager:
        items: list[QueueItem] = []
        if isinstance(data, list):
            for entry in data:
                if isinstance(entry, dict):
                    items.append(QueueItem.from_dict(entry))
        manager = cls(items)
        manager.reset_running()
        return manager

    def save(self, path: Path | None = None) -> None:
        target = path or data_file("queue.json")
        target.write_text(json.dumps(self.to_list(), indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | None = None) -> QueueManager:
        target = path or data_file("queue.json")
        if not target.is_file():
            return cls()
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls.from_list(data)
