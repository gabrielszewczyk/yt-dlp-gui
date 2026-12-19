from __future__ import annotations

import platform
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QComboBox,
    QWidget,
    QVBoxLayout,
)

from ..core.binaries import ffmpeg_required_for_request, find_ffmpeg
from ..core.downloader import DownloadRequest, DownloadWorker
from ..core.settings import AppSettings, load_settings, save_settings
from .ffmpeg_install import FfmpegInstallWorker
from .settings_dialog import SettingsDialog


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("yt-dlp GUI")
        self.resize(760, 460)

        self._settings = load_settings()
        self._thread: QThread | None = None
        self._worker: DownloadWorker | None = None
        self._ffmpeg_thread: QThread | None = None
        self._ffmpeg_worker: FfmpegInstallWorker | None = None
        self._last_output_dir: str | None = None

        self._build_ui()
        self._load_settings_into_ui()
        self._refresh_ffmpeg_status()

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        # URL
        grid.addWidget(QLabel("Video URL:"), 0, 0)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://...")
        grid.addWidget(self.url_edit, 0, 1, 1, 3)

        # Mode
        grid.addWidget(QLabel("Mode:"), 1, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Video", "video")
        self.mode_combo.addItem("Audio", "audio")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        grid.addWidget(self.mode_combo, 1, 1)

        # Quality
        grid.addWidget(QLabel("Quality:"), 1, 2)
        self.quality_combo = QComboBox()
        grid.addWidget(self.quality_combo, 1, 3)

        # Output dir
        grid.addWidget(QLabel("Save to:"), 2, 0)
        self.dir_edit = QLineEdit()
        grid.addWidget(self.dir_edit, 2, 1, 1, 2)
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.clicked.connect(self._choose_folder)
        grid.addWidget(self.browse_btn, 2, 3)

        root.addLayout(grid)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.download_btn = QPushButton("Download")
        self.download_btn.clicked.connect(self._on_download_clicked)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        self.cancel_btn.setEnabled(False)
        self.open_folder_btn = QPushButton("Open Folder")
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        self.settings_btn = QPushButton("Settings...")
        self.settings_btn.clicked.connect(self._open_settings)
        btn_row.addWidget(self.download_btn)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.open_folder_btn)
        btn_row.addWidget(self.settings_btn)
        root.addLayout(btn_row)

        # Progress
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)

        self.status_label = QLabel("Ready.")
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.status_label)

        self.ffmpeg_label = QLabel("ffmpeg: checking...")
        self.ffmpeg_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.ffmpeg_label.setStyleSheet("color: #555;")
        root.addWidget(self.ffmpeg_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Download log will appear here.")
        self.log_view.setMaximumBlockCount(2000)
        root.addWidget(self.log_view, 1)

    def _load_settings_into_ui(self) -> None:
        self.dir_edit.setText(self._settings.download_dir)
        # mode
        idx = self.mode_combo.findData(self._settings.mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self._rebuild_quality_options()
        # quality (after rebuild)
        qidx = self.quality_combo.findText(self._settings.quality)
        if qidx >= 0:
            self.quality_combo.setCurrentIndex(qidx)

    def _save_settings_from_ui(self) -> None:
        self._settings = AppSettings(
            download_dir=self.dir_edit.text().strip() or str(Path.home() / "Downloads"),
            mode=str(self.mode_combo.currentData() or "video"),
            quality=self.quality_combo.currentText() or "Best",
        )
        save_settings(self._settings)

    def _rebuild_quality_options(self) -> None:
        current = self.quality_combo.currentText()
        mode = str(self.mode_combo.currentData() or "video")
        self.quality_combo.blockSignals(True)
        self.quality_combo.clear()
        if mode == "audio":
            self.quality_combo.addItems(["Best"])
        else:
            self.quality_combo.addItems(["Best", "1080p", "720p"])
        # restore if possible
        idx = self.quality_combo.findText(current)
        if idx >= 0:
            self.quality_combo.setCurrentIndex(idx)
        self.quality_combo.blockSignals(False)

    @Slot()
    def _on_mode_changed(self) -> None:
        self._rebuild_quality_options()

    @Slot()
    def _choose_folder(self) -> None:
        start = self.dir_edit.text().strip() or str(Path.home() / "Downloads")
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", start)
        if folder:
            self.dir_edit.setText(folder)

    @Slot()
    def _open_output_folder(self) -> None:
        path = self.dir_edit.text().strip() or str(Path.home() / "Downloads")
        p = Path(path).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.resolve())))

    @Slot()
    def _open_settings(self) -> None:
        dialog = SettingsDialog(self)
        dialog.exec()
        self._refresh_ffmpeg_status()

    def _append_log(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.log_view.appendPlainText(text)

    def _set_busy(self, busy: bool) -> None:
        for w in [
            self.url_edit,
            self.mode_combo,
            self.quality_combo,
            self.dir_edit,
            self.browse_btn,
            self.download_btn,
            self.open_folder_btn,
            self.settings_btn,
        ]:
            w.setDisabled(busy)
        self.cancel_btn.setEnabled(busy)

    def _refresh_ffmpeg_status(self) -> None:
        status = find_ffmpeg()
        if status.ffmpeg_path:
            self.ffmpeg_label.setText(f"ffmpeg: found ({status.source}) — {status.ffmpeg_path}")
        else:
            self.ffmpeg_label.setText(
                f"ffmpeg: not found (required for audio). Manage it in Settings... "
                f"Managed dir: {status.managed_dir}"
            )

    def _current_request(self) -> DownloadRequest:
        return DownloadRequest(
            url=self.url_edit.text().strip(),
            output_dir=self.dir_edit.text().strip(),
            mode=str(self.mode_combo.currentData() or "video"),
            quality=self.quality_combo.currentText() or "Best",
            ffmpeg_location=self._resolve_ffmpeg_location_for_request(),
        )

    def _resolve_ffmpeg_location_for_request(self) -> str | None:
        # Pass explicit location when we know it (helps managed installs).
        status = find_ffmpeg()
        if not status.ffmpeg_path:
            return None
        # yt-dlp accepts a directory or executable path; pass directory for flexibility.
        return str(Path(status.ffmpeg_path).parent)

    @Slot()
    def _on_download_clicked(self) -> None:
        if self._thread is not None:
            return

        req = self._current_request()
        if not req.url:
            QMessageBox.warning(self, "Missing URL", "Please paste a video/audio URL.")
            return
        if not req.output_dir:
            QMessageBox.warning(self, "Missing folder", "Please choose a download folder.")
            return

        # Ensure output dir exists
        try:
            Path(req.output_dir).expanduser().mkdir(parents=True, exist_ok=True)
        except Exception as e:
            QMessageBox.critical(self, "Folder error", f"Could not create output folder:\n{e}")
            return

        # ffmpeg check for audio
        ff_status = find_ffmpeg()
        if ffmpeg_required_for_request(req.mode) and not ff_status.ffmpeg_path:
            self._prompt_ffmpeg_install_then_download(req)
            return

        self._start_download(req)

    def _prompt_ffmpeg_install_then_download(self, req: DownloadRequest) -> None:
        if platform.system() != "Darwin":
            QMessageBox.critical(
                self,
                "ffmpeg required",
                "Audio downloads require ffmpeg, but it was not found.\n\n"
                "Please install ffmpeg and make sure it is on your PATH, then try again.",
            )
            return

        msg = (
            "Audio downloads require ffmpeg, but it was not found on your system.\n\n"
            "Download and install a managed ffmpeg copy for this app now?\n\n"
            f"Install location:\n{find_ffmpeg().managed_dir}"
        )
        res = QMessageBox.question(self, "ffmpeg required", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if res != QMessageBox.Yes:
            return
        self._start_ffmpeg_install(req)

    def _start_ffmpeg_install(self, pending_req: DownloadRequest) -> None:
        if self._ffmpeg_thread is not None:
            return
        self._set_busy(True)
        self.cancel_btn.setEnabled(False)  # no cancel for installer in v1
        self.status_label.setText("Installing ffmpeg...")
        self.progress_bar.setRange(0, 0)  # indeterminate
        self._append_log("ffmpeg not found. Starting managed install...")

        self._ffmpeg_thread = QThread(self)
        self._ffmpeg_worker = FfmpegInstallWorker()
        self._ffmpeg_worker.moveToThread(self._ffmpeg_thread)
        self._ffmpeg_thread.started.connect(self._ffmpeg_worker.run)
        self._ffmpeg_worker.log.connect(self._append_log)
        self._ffmpeg_worker.progress.connect(self._on_ffmpeg_install_progress)

        def on_done(status: object, error: object) -> None:
            # cleanup install thread
            if self._ffmpeg_thread:
                self._ffmpeg_thread.quit()
                self._ffmpeg_thread.wait(2000)
                self._ffmpeg_thread.deleteLater()
            if self._ffmpeg_worker:
                self._ffmpeg_worker.deleteLater()
            self._ffmpeg_thread = None
            self._ffmpeg_worker = None

            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self._refresh_ffmpeg_status()

            if error is not None:
                self._set_busy(False)
                self.status_label.setText("ffmpeg install failed.")
                QMessageBox.critical(self, "ffmpeg install failed", f"Could not install ffmpeg:\n{error}")
                return

            self._append_log("ffmpeg installed. Starting download...")
            # Recompute ffmpeg location now that it's installed
            pending_req.ffmpeg_location = self._resolve_ffmpeg_location_for_request()
            self._set_busy(False)
            self._start_download(pending_req)

        self._ffmpeg_worker.finished.connect(on_done)
        self._ffmpeg_thread.start()

    @Slot(int, int)
    def _on_ffmpeg_install_progress(self, read: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int(min(100, read * 100 / total)))
        else:
            self.progress_bar.setRange(0, 0)

    def _start_download(self, req: DownloadRequest) -> None:
        if self._thread is not None:
            return
        self._save_settings_from_ui()
        self._last_output_dir = req.output_dir
        self.log_view.clear()
        self.progress_bar.setValue(0)
        self.status_label.setText("Starting download...")
        self._append_log(f"Mode: {req.mode} | Quality: {req.quality}")
        self._append_log(f"Output: {req.output_dir}")
        if req.ffmpeg_location:
            self._append_log(f"ffmpeg location: {req.ffmpeg_location}")

        self._thread = QThread(self)
        self._worker = DownloadWorker(req)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.started.connect(self._on_worker_started)
        self._worker.log.connect(self._append_log)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)

        self._set_busy(True)
        self._thread.start()

    @Slot(str)
    def _on_worker_started(self, url: str) -> None:
        self.status_label.setText("Downloading...")

    @Slot(dict)
    def _on_progress(self, payload: dict) -> None:
        status = payload.get("status")
        percent = payload.get("percent")
        title = payload.get("title") or ""
        if isinstance(percent, (int, float)):
            self.progress_bar.setValue(int(max(0, min(100, round(percent)))))
        if status == "downloading":
            speed = payload.get("speed")
            eta = payload.get("eta")
            speed_s = f"{speed / 1024 / 1024:.2f} MB/s" if isinstance(speed, (int, float)) and speed > 0 else "-"
            eta_s = f"{int(eta)}s" if isinstance(eta, (int, float)) and eta >= 0 else "-"
            name = f" — {title}" if title else ""
            pct_s = f"{percent:.1f}%" if isinstance(percent, (int, float)) else "..."
            self.status_label.setText(f"Downloading {pct_s} ({speed_s}, ETA {eta_s}){name}")
        elif status == "finished":
            self.status_label.setText("Download finished. Processing...")

    @Slot(dict)
    def _on_finished(self, result: dict) -> None:
        status = result.get("status")
        if status == "success":
            self.progress_bar.setValue(100)
            self.status_label.setText("Done.")
            self._append_log("Completed successfully.")
            QMessageBox.information(self, "Download complete", "Download completed successfully.")
        elif status == "cancelled":
            self.status_label.setText("Cancelled.")
            self._append_log("Cancelled.")
        else:
            err = result.get("error") or "Unknown error"
            self.status_label.setText("Error.")
            self._append_log(f"Error: {err}")
            QMessageBox.critical(self, "Download failed", f"Download failed:\n\n{err}")

        self._set_busy(False)

    @Slot()
    def _on_cancel_clicked(self) -> None:
        if self._worker is None:
            return
        self._append_log("Cancelling...")
        self.status_label.setText("Cancelling...")
        # Call slot on worker object directly; it only flips a flag (thread-safe enough for this use).
        self._worker.cancel()
        self.cancel_btn.setEnabled(False)

    @Slot()
    def _cleanup_thread(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
        if self._thread is not None:
            self._thread.deleteLater()
        self._worker = None
        self._thread = None
        # Ensure UI state is consistent
        self.cancel_btn.setEnabled(False)
        for w in [
            self.url_edit,
            self.mode_combo,
            self.quality_combo,
            self.dir_edit,
            self.browse_btn,
            self.download_btn,
            self.open_folder_btn,
            self.settings_btn,
        ]:
            w.setDisabled(False)
        self._refresh_ffmpeg_status()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        # Best-effort: ask worker to stop; don't block long.
        if self._worker is not None:
            try:
                self._worker.cancel()
            except Exception:
                pass
        if self._thread is not None and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(1500)
        self._save_settings_from_ui()
        super().closeEvent(event)
