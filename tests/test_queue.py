import json
import tempfile
import unittest
from pathlib import Path

from yt_dlp_gui.core.queue import (
    STATUS_CANCELLED,
    STATUS_DONE,
    STATUS_PENDING,
    STATUS_RUNNING,
    QueueManager,
)


class TestQueueManager(unittest.TestCase):
    def test_add_and_find(self):
        q = QueueManager()
        item = q.add("  https://example.com/a  ", {"mode": "video"})
        self.assertEqual(item.url, "https://example.com/a")
        self.assertEqual(item.status, STATUS_PENDING)
        self.assertIs(q.find(item.id), item)
        self.assertEqual(q.pending_count(), 1)

    def test_remove_only_pending(self):
        q = QueueManager()
        pending = q.add("https://example.com/a", {})
        running = q.add("https://example.com/b", {})
        running.status = STATUS_RUNNING

        self.assertFalse(q.remove(running.id))
        self.assertTrue(q.remove(pending.id))
        self.assertEqual([i.id for i in q.items], [running.id])

    def test_next_pending_marks_running(self):
        q = QueueManager()
        first = q.add("https://example.com/1", {})
        q.add("https://example.com/2", {})

        picked = q.next_pending()
        self.assertEqual(picked.id, first.id)
        self.assertEqual(first.status, STATUS_RUNNING)

    def test_next_pending_none(self):
        q = QueueManager()
        item = q.add("https://example.com/1", {})
        item.status = STATUS_DONE
        self.assertIsNone(q.next_pending())

    def test_clear_finished(self):
        q = QueueManager()
        done = q.add("https://example.com/1", {})
        error = q.add("https://example.com/2", {})
        pending = q.add("https://example.com/3", {})
        q.mark_done(done.id)
        q.mark_error(error.id, "boom")

        removed = q.clear_finished()
        self.assertEqual(removed, 2)
        self.assertEqual([i.id for i in q.items], [pending.id])

    def test_progress_clamped(self):
        q = QueueManager()
        item = q.add("https://example.com/1", {})
        q.update_progress(item.id, 150.0, "Some title")
        self.assertEqual(item.progress, 100.0)
        self.assertEqual(item.title, "Some title")
        q.update_progress(item.id, -5)
        self.assertEqual(item.progress, 0.0)

    def test_retry_resets_finished_item(self):
        q = QueueManager()
        item = q.add("https://example.com/1", {})
        q.mark_error(item.id, "boom")
        item.progress = 42.0
        self.assertTrue(q.retry(item.id))
        self.assertEqual(item.status, STATUS_PENDING)
        self.assertEqual(item.progress, 0.0)
        self.assertEqual(item.error, "")

    def test_retry_ignores_running(self):
        q = QueueManager()
        item = q.add("https://example.com/1", {})
        item.status = STATUS_RUNNING
        self.assertFalse(q.retry(item.id))

    def test_update_options(self):
        q = QueueManager()
        item = q.add("https://example.com/1", {"mode": "video"})
        self.assertTrue(q.update_options(item.id, {"mode": "audio"}))
        self.assertEqual(item.options, {"mode": "audio"})
        item.status = STATUS_RUNNING
        self.assertFalse(q.update_options(item.id, {"mode": "video"}))

    def test_move(self):
        q = QueueManager()
        a = q.add("a", {})
        b = q.add("b", {})
        c = q.add("c", {})
        self.assertTrue(q.move(c.id, -1))
        self.assertEqual([i.id for i in q.items], [a.id, c.id, b.id])
        self.assertFalse(q.move(c.id, -5))
        self.assertTrue(q.move(a.id, 1))
        self.assertEqual([i.id for i in q.items], [c.id, a.id, b.id])

    def test_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "queue.json"
            q = QueueManager()
            a = q.add("https://example.com/1", {"mode": "audio"})
            b = q.add("https://example.com/2", {"mode": "video"})
            q.mark_done(a.id)
            b.status = STATUS_RUNNING
            q.save(path)

            loaded = QueueManager.load(path)
            self.assertEqual(len(loaded.items), 2)
            self.assertEqual(loaded.items[0].status, STATUS_DONE)
            # Running items from a previous session are marked cancelled.
            self.assertEqual(loaded.items[1].status, STATUS_CANCELLED)

    def test_load_missing_and_malformed(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "queue.json"
            self.assertTrue(QueueManager.load(path).is_empty())
            path.write_text("not json", encoding="utf-8")
            self.assertTrue(QueueManager.load(path).is_empty())
            path.write_text(json.dumps([{"url": "https://x"}, "junk", 42]), encoding="utf-8")
            loaded = QueueManager.load(path)
            self.assertEqual(len(loaded.items), 1)
            self.assertEqual(loaded.items[0].url, "https://x")


if __name__ == "__main__":
    unittest.main()
