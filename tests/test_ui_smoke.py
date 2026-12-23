import os

# Ensure Qt works without a window server (CI / headless).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402


class UiSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_settings_dialog_builds(self):
        from yt_dlp_gui.ui.settings_dialog import SettingsDialog

        dialog = SettingsDialog()
        try:
            self.assertTrue(dialog.windowTitle())
            self.assertTrue(dialog.install_btn.text())
            self.assertIn("Managed install folder", dialog.ffmpeg_dir_label.text())
        finally:
            dialog.deleteLater()

    def test_probe_worker_constructs(self):
        from yt_dlp_gui.ui.probe import ProbeWorker

        worker = ProbeWorker("https://example.com/video")
        self.assertEqual(worker.url, "https://example.com/video")

    def test_template_builder_dialog(self):
        from yt_dlp_gui.ui.template_builder import TemplateBuilderDialog

        dialog = TemplateBuilderDialog("%(title)s.%(ext)s")
        try:
            self.assertIn("Example Video Title", dialog.preview_label.text())
            dialog.template_edit.setText("%(uploader)s/%(upload_date>%Y)s")
            self.assertIn("Example Channel/2024", dialog.preview_label.text())
            self.assertEqual(dialog.template(), "%(uploader)s/%(upload_date>%Y)s")
        finally:
            dialog.deleteLater()

    def test_parallel_scheduler_fills_slots(self):
        from yt_dlp_gui.core.queue import QueueManager
        from yt_dlp_gui.ui.main_window import MainWindow

        window = MainWindow()
        try:
            window._queue = QueueManager()
            window._queue.save = lambda path=None: None  # type: ignore[method-assign]
            window.parallel_spin.setValue(2)
            for url in ("https://example.com/a", "https://example.com/b", "https://example.com/c"):
                window.url_edit.setText(url)
                window._add_to_queue()

            started: list[str] = []

            def fake_launch(item):
                started.append(item.id)
                window._workers[item.id] = (None, None)  # type: ignore[assignment]

            window._launch_item = fake_launch  # type: ignore[method-assign]
            window._queue_running = True
            window._fill_worker_slots()

            self.assertEqual(len(started), 2)
            self.assertEqual(window._queue.pending_count(), 1)

            window._workers.pop(started[0])
            window._fill_worker_slots()
            self.assertEqual(len(started), 3)
            self.assertEqual(window._queue.pending_count(), 0)

            for item_id in list(window._workers):
                window._workers.pop(item_id)
            window._fill_worker_slots()
            self.assertFalse(window._queue_running)
        finally:
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
