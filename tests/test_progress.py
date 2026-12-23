import unittest
from types import SimpleNamespace

from yt_dlp_gui.core.progress import overall_progress, queue_progress


class TestOverallProgress(unittest.TestCase):
    def test_without_playlist(self):
        self.assertEqual(overall_progress(42.5), 42.5)
        self.assertEqual(overall_progress(None), 0.0)
        self.assertEqual(overall_progress(150), 100.0)
        self.assertEqual(overall_progress(-5), 0.0)

    def test_single_file_of_playlist(self):
        # First item of 4 at 50% -> 12.5% overall
        self.assertAlmostEqual(overall_progress(50, 1, 4), 12.5)
        # Second item at 50% -> (1 + 0.5) / 4 = 37.5%
        self.assertAlmostEqual(overall_progress(50, 2, 4), 37.5)
        # Last item at 100% -> 100%
        self.assertAlmostEqual(overall_progress(100, 4, 4), 100.0)

    def test_invalid_index_is_clamped(self):
        self.assertAlmostEqual(overall_progress(100, 9, 4), 100.0)
        self.assertAlmostEqual(overall_progress(0, 0, 4), 0.0)

    def test_missing_count_falls_back_to_percent(self):
        self.assertEqual(overall_progress(33, 2, None), 33.0)


class TestQueueProgress(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(queue_progress([]), 0.0)

    def test_mixed_statuses(self):
        items = [
            SimpleNamespace(status="done", progress=100.0),
            SimpleNamespace(status="error", progress=10.0),
            SimpleNamespace(status="running", progress=50.0),
            SimpleNamespace(status="pending", progress=0.0),
        ]
        # (100 + 100 + 50 + 0) / 4
        self.assertAlmostEqual(queue_progress(items), 62.5)

    def test_all_pending(self):
        items = [SimpleNamespace(status="pending", progress=0.0) for _ in range(3)]
        self.assertEqual(queue_progress(items), 0.0)


if __name__ == "__main__":
    unittest.main()
