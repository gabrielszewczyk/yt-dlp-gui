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


if __name__ == "__main__":
    unittest.main()
