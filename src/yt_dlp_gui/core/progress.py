from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def overall_progress(
    percent: float | None,
    playlist_index: int | None = None,
    playlist_count: int | None = None,
) -> float:
    """Progress of the whole playlist/channel item, not just the current file.

    With a playlist index/count, the current file's progress is placed inside the
    playlist: item 3 of 25 at 50% -> ((3 - 1) + 0.5) / 25 = 10%.
    """
    if percent is None:
        return 0.0
    current = _clamp(float(percent))
    if playlist_index and playlist_count and playlist_count > 0:
        index = max(1, min(int(playlist_index), int(playlist_count)))
        return _clamp(((index - 1) + current / 100.0) / int(playlist_count) * 100.0)
    return current


class _QueueLike(Protocol):
    status: str
    progress: float


def queue_progress(items: Iterable[_QueueLike]) -> float:
    """Overall queue progress: finished items count as 100%, running ones by their progress."""
    finished = {"done", "error", "cancelled"}
    total = 0.0
    count = 0
    for item in items:
        count += 1
        if item.status in finished:
            total += 100.0
        elif item.status == "running":
            total += _clamp(float(item.progress))
    return total / count if count else 0.0
