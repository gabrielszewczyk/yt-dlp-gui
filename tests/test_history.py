import tempfile
import unittest
from pathlib import Path

from yt_dlp_gui.core.history import HistoryEntry, HistoryStore


class TestHistoryStore(unittest.TestCase):
    def test_add_newest_first_and_persist(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "history.json"
            store = HistoryStore(path=path, max_entries=10)
            store.add(HistoryEntry(title="A", path="/tmp/a.mp4"))
            store.add(HistoryEntry(title="B", path="/tmp/b.mp3", mode="audio"))

            self.assertEqual([e.title for e in store.entries], ["B", "A"])

            reloaded = HistoryStore(path=path, max_entries=10)
            self.assertEqual([e.title for e in reloaded.entries], ["B", "A"])
            self.assertEqual(reloaded.entries[0].mode, "audio")

    def test_max_entries(self):
        with tempfile.TemporaryDirectory() as td:
            store = HistoryStore(path=Path(td) / "history.json", max_entries=2)
            for i in range(4):
                store.add(HistoryEntry(title=str(i), path=f"/tmp/{i}"))
            self.assertEqual([e.title for e in store.entries], ["3", "2"])

    def test_clear(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "history.json"
            store = HistoryStore(path=path)
            store.add(HistoryEntry(title="A", path="/tmp/a"))
            store.clear()
            self.assertEqual(store.entries, [])
            self.assertEqual(HistoryStore(path=path).entries, [])

    def test_malformed_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "history.json"
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(HistoryStore(path=path).entries, [])


if __name__ == "__main__":
    unittest.main()
