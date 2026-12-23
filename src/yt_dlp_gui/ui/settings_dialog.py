from __future__ import annotations

import platform
import sys
from pathlib import Path

import yt_dlp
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
from ..core.options import detect_js_runtimes
from .ffmpeg_install import FfmpegInstallWorker
from .ytdlp_update import YtDlpWorker


class SettingsDialog(QDialog):
    """Settings window: dependency status and managed ffmpeg installation."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(640, 460)

        self._thread: QThread | None = None
        self._worker: FfmpegInstallWorker | None = None
        self._ytdlp_thread: QThread | None = None
        self._ytdlp_worker: YtDlpWorker | None = None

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

        # --- yt-dlp group ---------------------------------------------------
        ytdlp_group = QGroupBox("yt-dlp")
        ytdlp_layout = QVBoxLayout(ytdlp_group)
        ytdlp_layout.setSpacing(8)

        self.ytdlp_version_label = QLabel(f"Installed: {yt_dlp.version.__version__}")
        self.ytdlp_version_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ytdlp_layout.addWidget(self.ytdlp_version_label)

        self.ytdlp_latest_label = QLabel("Latest: not checked")
        self.ytdlp_latest_label.setStyleSheet("color: #555;")
        ytdlp_layout.addWidget(self.ytdlp_latest_label)

        self.js_runtime_label = QLabel("")
        self.js_runtime_label.setStyleSheet("color: #555;")
        self.js_runtime_label.setWordWrap(True)
        ytdlp_layout.addWidget(self.js_runtime_label)

        ytdlp_buttons = QHBoxLayout()
        self.check_ytdlp_btn = QPushButton("Check for updates")
        self.check_ytdlp_btn.clicked.connect(self._check_ytdlp)
        self.update_ytdlp_btn = QPushButton("Update yt-dlp")
        self.update_ytdlp_btn.clicked.connect(self._update_ytdlp)
        ytdlp_buttons.addWidget(self.check_ytdlp_btn)
        ytdlp_buttons.addWidget(self.update_ytdlp_btn)
        ytdlp_buttons.addStretch(1)
        ytdlp_layout.addLayout(ytdlp_buttons)

        self.ytdlp_log = QPlainTextEdit()
        self.ytdlp_log.setReadOnly(True)
        self.ytdlp_log.setMaximumBlockCount(500)
        self.ytdlp_log.setPlaceholderText("yt-dlp update log")
        self.ytdlp_log.setVisible(False)
        ytdlp_layout.addWidget(self.ytdlp_log)

        root.addWidget(ytdlp_group)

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

        runtimes = detect_js_runtimes()
        if runtimes:
            self.js_runtime_label.setText(f"JavaScript runtime: {', '.join(runtimes)}")
        else:
            self.js_runtime_label.setText(
                "JavaScript runtime: not found – YouTube extraction may fail (install Node or Deno)"
            )

        frozen = bool(getattr(sys, "frozen", False))
        self.update_ytdlp_btn.setEnabled(not frozen and self._ytdlp_thread is None)
        if frozen:
            self.update_ytdlp_btn.setToolTip(
                "Packaged build – download a newer release of the app instead of updating yt-dlp."
            )

        self.python_label.setText(f"Python: {platform.python_version()} ({platform.python_implementation()})")
        self.platform_label.setText(f"Platform: {platform.platform()}")

    @Slot()
    def _open_managed_dir(self) -> None:
        p = Path(find_ffmpeg().managed_dir)
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.resolve())))

    # ------------------------------------------------------------------ yt-dlp
    @Slot()
    def _check_ytdlp(self) -> None:
        self._start_ytdlp_worker("check")

    @Slot()
    def _update_ytdlp(self) -> None:
        self._start_ytdlp_worker("update")

    def _start_ytdlp_worker(self, action: str) -> None:
        if self._ytdlp_thread is not None:
            return
        self.check_ytdlp_btn.setEnabled(False)
        self.update_ytdlp_btn.setEnabled(False)
        self.ytdlp_log.setVisible(True)
        self.ytdlp_log.clear()

        self._ytdlp_thread = QThread(self)
        self._ytdlp_worker = YtDlpWorker(action)
        self._ytdlp_worker.moveToThread(self._ytdlp_thread)
        self._ytdlp_thread.started.connect(self._ytdlp_worker.run)
        self._ytdlp_worker.log.connect(self.ytdlp_log.appendPlainText)
        self._ytdlp_worker.check_result.connect(self._on_ytdlp_check_result)
        self._ytdlp_worker.finished.connect(self._on_ytdlp_finished)
        self._ytdlp_thread.start()

    @Slot(str, str)
    def _on_ytdlp_check_result(self, current: str, latest: str) -> None:
        if not latest:
            self.ytdlp_latest_label.setText("Latest: could not determine")
        elif latest == current:
            self.ytdlp_latest_label.setText(f"Latest: {latest} (up to date)")
        else:
            self.ytdlp_latest_label.setText(f"Latest: {latest} (update available)")

    @Slot(object)
    def _on_ytdlp_finished(self, error: object) -> None:
        if self._ytdlp_thread is not None:
            self._ytdlp_thread.quit()
            self._ytdlp_thread.wait(3000)
            self._ytdlp_thread.deleteLater()
        if self._ytdlp_worker is not None:
            self._ytdlp_worker.deleteLater()
        self._ytdlp_thread = None
        self._ytdlp_worker = None

        frozen = bool(getattr(sys, "frozen", False))
        self.check_ytdlp_btn.setEnabled(True)
        self.update_ytdlp_btn.setEnabled(not frozen)
        if error is not None:
            self.ytdlp_log.appendPlainText(f"Failed: {error}")
            QMessageBox.critical(self, "yt-dlp", str(error))
        else:
            self.ytdlp_version_label.setText(f"Installed: {yt_dlp.version.__version__}")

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
        if self._thread is not None or self._ytdlp_thread is not None:
            QMessageBox.information(
                self,
                "Install in progress",
                "Please wait for the ffmpeg installation to finish before closing this window.",
            )
            event.ignore()
            return
        super().closeEvent(event)

    def reject(self) -> None:
        if self._thread is not None or self._ytdlp_thread is not None:
            QMessageBox.information(
                self,
                "Install in progress",
                "Please wait for the ffmpeg installation to finish before closing this window.",
            )
            return
        super().reject()
