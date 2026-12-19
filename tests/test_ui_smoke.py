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


if __name__ == "__main__":
    unittest.main()
