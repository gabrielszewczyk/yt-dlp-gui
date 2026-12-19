from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("yt-dlp-gui")
    app.setOrganizationName("yt-dlp-gui")
    app.setOrganizationDomain("local.yt-dlp-gui")

    window = MainWindow()
    window.show()
    return app.exec()
