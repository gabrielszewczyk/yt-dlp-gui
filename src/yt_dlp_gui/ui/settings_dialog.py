from __future__ import annotations

import platform
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from ..core.binaries import find_ffmpeg, verify_ffmpeg
from .ffmpeg_install import FfmpegInstallWorker


class SettingsDialog(QDialog):
    """Settings window: dependency status and managed ffmpeg installation."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(640, 460)

        self._thread: QThread | None = None
        self._worker: FfmpegInstallWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # --- ffmpeg group -------------------------------------------------
        ff_group = QGroupBox("FFmpeg (required for audio downloads and some video merges)")
        ff_layout = QVBoxLayout(ff_group)
        ff_layout.setSpacing(8)

        self.ffmpeg_status_label = QLabel("checking...")
        self.ffmpeg_status_label.setWordWrap(True)
        self.ffmpeg_status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ff_layout.addWidget(self.ffmpeg_status_label)

        self.ffmpeg_path_label = QLabel("")
        self.ffmpeg_path_label.setWordWrap(True)
        self.ffmpeg_path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.ffmpeg_path_label.setStyleSheet("color: #555;")
        ff_layout.addWidget(self.ffmpeg_path_label)

        self.ffmpeg_dir_label = QLabel("")
        self.ffmpeg_dir_label.setWordWrap(True)
        self.ffmpeg_dir_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.ffmpeg_dir_label.setStyleSheet("color: #555;")
        ff_layout.addWidget(self.ffmpeg_dir_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.install_btn = QPushButton("Download / Update FFmpeg")
        self.install_btn.clicked.connect(self._on_install_clicked)
        self.recheck_btn = QPushButton("Re-check")
        self.recheck_btn.clicked.connect(self._refresh_status)
        self.open_dir_btn = QPushButton("Open Folder")
        self.open_dir_btn.clicked.connect(self._open_managed_dir)
        btn_row.addWidget(self.install_btn)
        btn_row.addWidget(self.recheck_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.open_dir_btn)
        ff_layout.addLayout(btn_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        ff_layout.addWidget(self.progress_bar)

        self.install_log = QPlainTextEdit()
        self.install_log.setReadOnly(True)
        self.install_log.setPlaceholderText("Installation log will appear here.")
        self.install_log.setMaximumBlockCount(1000)
        self.install_log.setVisible(False)
        ff_layout.addWidget(self.install_log, 1)

        root.addWidget(ff_group, 1)

        # --- info group ---------------------------------------------------
        info_group = QGroupBox("Environment")
        info_layout = QVBoxLayout(info_group)
        info_layout.setSpacing(4)

        self.python_label = QLabel("")
        self.python_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info_layout.addWidget(self.python_label)

        self.platform_label = QLabel("")
        self.platform_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info_layout.addWidget(self.platform_label)

        root.addWidget(info_group)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._refresh_status()

    # ------------------------------------------------------------------ status
    @Slot()
    def _refresh_status(self) -> None:
        status = find_ffmpeg()
        self.ffmpeg_dir_label.setText(f"Managed install folder: {status.managed_dir}")

        if status.ffmpeg_path:
            ok, msg = verify_ffmpeg(status.ffmpeg_path)
            if ok:
                self.ffmpeg_status_label.setText(f"FFmpeg found ({status.source}). {msg}")
                self.ffmpeg_status_label.setStyleSheet("color: #1a7f37;")
            else:
                self.ffmpeg_status_label.setText(f"FFmpeg found ({status.source}) but verification failed: {msg}")
                self.ffmpeg_status_label.setStyleSheet("color: #b35900;")
            self.ffmpeg_path_label.setText(f"ffmpeg: {status.ffmpeg_path}" + (f"\nffprobe: {status.ffprobe_path}" if status.ffprobe_path else "\nffprobe: not found"))
        else:
            self.ffmpeg_status_label.setText("FFmpeg not found. Audio downloads will not work until it is installed.")
            self.ffmpeg_status_label.setStyleSheet("color: #b00020;")
            self.ffmpeg_path_label.setText("Install it below, or install it yourself and make sure it is on PATH.")

        can_install = platform.system() in {"Darwin", "Windows"}
        self.install_btn.setEnabled(can_install and self._thread is None)
        if not can_install:
            self.install_btn.setToolTip("Automatic download is currently implemented for macOS and Windows only.")

        self.python_label.setText(f"Python: {platform.python_version()} ({platform.python_implementation()})")
        self.platform_label.setText(f"Platform: {platform.platform()}")

    @Slot()
    def _open_managed_dir(self) -> None:
        p = Path(find_ffmpeg().managed_dir)
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.resolve())))

    # ----------------------------------------------------------------- install
    @Slot()
    def _on_install_clicked(self) -> None:
        if self._thread is not None:
            return

        if platform.system() not in {"Darwin", "Windows"}:
            QMessageBox.information(
                self,
                "Not supported",
                "Automatic ffmpeg download is currently implemented for macOS and Windows only.\n\n"
                "Please install ffmpeg manually and make sure it is on PATH.",
            )
            return

        self.install_btn.setEnabled(False)
        self.recheck_btn.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)  # indeterminate until we know size
        self.progress_bar.setValue(0)
        self.install_log.setVisible(True)
        self.install_log.clear()
        self._append_log("Starting managed ffmpeg install...")

        self._thread = QThread(self)
        self._worker = FfmpegInstallWorker()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self._append_log)
        self._worker.progress.connect(self._on_install_progress)
        self._worker.finished.connect(self._on_install_finished)
        self._thread.start()

    @Slot(int, int)
    def _on_install_progress(self, read: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int(min(100, read * 100 / total)))
        else:
            self.progress_bar.setRange(0, 0)

    @Slot(object, object)
    def _on_install_finished(self, status: object, error: object) -> None:
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)
            self._thread.deleteLater()
        if self._worker is not None:
            self._worker.deleteLater()
        self._thread = None
        self._worker = None

        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        self.recheck_btn.setEnabled(True)
        self._refresh_status()

        if error is not None:
            self._append_log(f"Install failed: {error}")
            QMessageBox.critical(self, "FFmpeg install failed", f"Could not install ffmpeg:\n\n{error}")
            return

        self._append_log("FFmpeg installed successfully.")
        QMessageBox.information(self, "FFmpeg installed", "Managed ffmpeg was installed successfully.")

    def _append_log(self, text: str) -> None:
        text = (text or "").strip()
        if text:
            self.install_log.appendPlainText(text)

    # ------------------------------------------------------------------ close
    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._thread is not None:
            QMessageBox.information(
                self,
                "Install in progress",
                "Please wait for the ffmpeg installation to finish before closing this window.",
            )
            event.ignore()
            return
        super().closeEvent(event)

    def reject(self) -> None:
        if self._thread is not None:
            QMessageBox.information(
                self,
                "Install in progress",
                "Please wait for the ffmpeg installation to finish before closing this window.",
            )
            return
        super().reject()
