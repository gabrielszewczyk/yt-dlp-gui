from __future__ import annotations

import platform
import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.binaries import ffmpeg_required_for_request, find_ffmpeg
from ..core.downloader import DownloadRequest, DownloadWorker
from ..core.history import HistoryEntry, HistoryStore
from ..core.options import (
    AUDIO_CONTAINERS,
    DEFAULT_FILENAME_TEMPLATE,
    FILENAME_PRESETS,
    VIDEO_CODECS,
    VIDEO_CONTAINERS,
    VIDEO_QUALITIES,
)
from ..core.presets import PresetStore
from ..core.queue import (
    STATUS_CANCELLED,
    STATUS_DONE,
    STATUS_ERROR,
    STATUS_PENDING,
    STATUS_RUNNING,
    QueueItem,
    QueueManager,
)
from ..core.settings import AppSettings, load_settings, save_settings
from .probe import ProbeWorker
from .settings_dialog import SettingsDialog

_STATUS_LABELS = {
    STATUS_PENDING: "Pending",
    STATUS_RUNNING: "Downloading",
    STATUS_DONE: "Done",
    STATUS_ERROR: "Error",
    STATUS_CANCELLED: "Cancelled",
}


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("yt-dlp GUI")
        self.resize(900, 680)

        self._settings = load_settings()
        self._container_choices = {
            "video": self._settings.video_container,
            "audio": self._settings.audio_container,
        }

        # Download worker state
        self._thread: QThread | None = None
        self._worker: DownloadWorker | None = None

        # Queue state
        self._queue = QueueManager.load()
        self._queue_running = False
        self._current_item_id: str | None = None

        # Stores
        self._history = HistoryStore()
        self._presets = PresetStore()

        # Source-audio probe state
        self._probe_thread: QThread | None = None
        self._probe_worker: ProbeWorker | None = None
        self._probe_url = ""
        self._probe_info: dict | None = None
        self._probe_error = ""

        self._build_ui()
        self._load_settings_into_ui()
        self._refresh_ffmpeg_status()
        self._refresh_presets_combo(self._settings.last_preset)
        self._refresh_queue_table()
        self._refresh_history_table()

    # ===================================================================== UI
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self.tabs.addTab(self._build_download_tab(), "Download")
        self.tabs.addTab(self._build_history_tab(), "History")

    def _build_download_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # URL + add to queue
        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("Video URL:"))
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://...")
        self.url_edit.returnPressed.connect(self._add_to_queue)
        self.url_edit.editingFinished.connect(self._maybe_probe_url)
        url_row.addWidget(self.url_edit, 1)
        self.add_queue_btn = QPushButton("Add to queue")
        self.add_queue_btn.clicked.connect(self._add_to_queue)
        url_row.addWidget(self.add_queue_btn)
        layout.addLayout(url_row)

        # Basic options
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        grid.addWidget(QLabel("Mode:"), 0, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Video", "video")
        self.mode_combo.addItem("Audio", "audio")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        grid.addWidget(self.mode_combo, 0, 1)

        grid.addWidget(QLabel("Quality:"), 0, 2)
        self.quality_combo = QComboBox()
        grid.addWidget(self.quality_combo, 0, 3)

        grid.addWidget(QLabel("Save to:"), 1, 0)
        self.dir_edit = QLineEdit()
        grid.addWidget(self.dir_edit, 1, 1, 1, 2)
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.clicked.connect(self._choose_folder)
        grid.addWidget(self.browse_btn, 1, 3)
        self.open_folder_btn = QPushButton("Open")
        self.open_folder_btn.setToolTip("Open the download folder")
        self.open_folder_btn.clicked.connect(self._open_output_folder)
        grid.addWidget(self.open_folder_btn, 1, 4)
        layout.addLayout(grid)

        # Advanced options are collapsed by default to keep the window simple.
        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setText("Advanced options")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setChecked(False)
        self.advanced_toggle.setArrowType(Qt.RightArrow)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        layout.addWidget(self.advanced_toggle, 0, Qt.AlignLeft)

        advanced = QWidget()
        advanced_layout = QVBoxLayout(advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(8)
        self.advanced_widget = advanced
        layout.addWidget(advanced)
        advanced.setVisible(False)

        # Output file options
        output_group = QGroupBox("Output file")
        out_grid = QGridLayout(output_group)
        out_grid.setHorizontalSpacing(10)
        out_grid.setVerticalSpacing(8)

        out_grid.addWidget(QLabel("Filename:"), 0, 0)
        self.filename_preset_combo = QComboBox()
        for preset_name in FILENAME_PRESETS:
            self.filename_preset_combo.addItem(preset_name)
        self.filename_preset_combo.addItem("Custom...")
        out_grid.addWidget(self.filename_preset_combo, 0, 1)
        self.filename_edit = QLineEdit()
        self.filename_edit.setPlaceholderText(DEFAULT_FILENAME_TEMPLATE)
        self.filename_edit.setToolTip("yt-dlp output template, e.g. %(title)s [%(id)s].%(ext)s")
        out_grid.addWidget(self.filename_edit, 0, 2, 1, 3)
        self.filename_preset_combo.currentTextChanged.connect(self._on_filename_preset_changed)

        out_grid.addWidget(QLabel("Format:"), 1, 0)
        self.container_combo = QComboBox()
        self.container_combo.currentIndexChanged.connect(self._on_container_changed)
        out_grid.addWidget(self.container_combo, 1, 1)

        self.video_codec_label = QLabel("Video codec:")
        out_grid.addWidget(self.video_codec_label, 1, 2)
        self.video_codec_combo = QComboBox()
        codec_labels = {
            "auto": "Auto",
            "h264": "H.264",
            "h265": "H.265 (HEVC)",
            "vp9": "VP9",
            "av1": "AV1",
        }
        for value in VIDEO_CODECS:
            self.video_codec_combo.addItem(codec_labels.get(value, value.upper()), value)
        out_grid.addWidget(self.video_codec_combo, 1, 3)

        self.audio_quality_label = QLabel("Audio quality:")
        out_grid.addWidget(self.audio_quality_label, 1, 2)
        self.audio_quality_combo = QComboBox()
        for label, value in (
            ("Best", "Best"),
            ("128 kbps", "128"),
            ("192 kbps", "192"),
            ("320 kbps", "320"),
        ):
            self.audio_quality_combo.addItem(label, value)
        self.audio_quality_combo.currentIndexChanged.connect(self._update_audio_hint)
        out_grid.addWidget(self.audio_quality_combo, 1, 3)

        self.keep_original_check = QCheckBox("Keep original file")
        out_grid.addWidget(self.keep_original_check, 1, 4)

        self.audio_hint_label = QLabel("")
        self.audio_hint_label.setWordWrap(True)
        self.audio_hint_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        out_grid.addWidget(self.audio_hint_label, 2, 0, 1, 4)

        self.embed_metadata_check = QCheckBox("Embed metadata")
        self.embed_metadata_check.setToolTip(
            "Embed title, artist, description and chapters into the downloaded file (requires ffmpeg)."
        )
        out_grid.addWidget(self.embed_metadata_check, 2, 4)

        advanced_layout.addWidget(output_group)

        # Playlist options
        playlist_row = QHBoxLayout()
        self.playlist_check = QCheckBox("Entire playlist")
        self.playlist_items_edit = QLineEdit()
        self.playlist_items_edit.setPlaceholderText("Items (e.g. 1-10), optional")
        self.playlist_items_edit.setMaximumWidth(220)
        self.playlist_items_edit.setEnabled(False)
        self.playlist_check.toggled.connect(self.playlist_items_edit.setEnabled)
        playlist_row.addWidget(self.playlist_check)
        playlist_row.addWidget(self.playlist_items_edit)
        playlist_row.addStretch(1)
        advanced_layout.addLayout(playlist_row)

        # Presets
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Preset:"))
        self.preset_combo = QComboBox()
        preset_row.addWidget(self.preset_combo, 1)
        self.apply_preset_btn = QPushButton("Apply")
        self.apply_preset_btn.clicked.connect(self._apply_preset)
        self.save_preset_btn = QPushButton("Save as...")
        self.save_preset_btn.clicked.connect(self._save_preset)
        self.delete_preset_btn = QPushButton("Delete")
        self.delete_preset_btn.clicked.connect(self._delete_preset)
        preset_row.addWidget(self.apply_preset_btn)
        preset_row.addWidget(self.save_preset_btn)
        preset_row.addWidget(self.delete_preset_btn)
        advanced_layout.addLayout(preset_row)

        # Queue
        queue_group = QGroupBox("Queue")
        queue_layout = QVBoxLayout(queue_group)
        self.queue_table = QTableWidget(0, 4)
        self.queue_table.setHorizontalHeaderLabels(["Title / URL", "Mode", "Status", "Progress"])
        self.queue_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3):
            self.queue_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.queue_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.queue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.queue_table.verticalHeader().setVisible(False)
        queue_layout.addWidget(self.queue_table, 1)

        queue_buttons = QHBoxLayout()
        self.start_btn = QPushButton("Start queue")
        self.start_btn.clicked.connect(self._start_queue)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self._stop_queue)
        self.stop_btn.setEnabled(False)
        self.remove_btn = QPushButton("Remove selected")
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_queue_btn = QPushButton("Clear finished")
        self.clear_queue_btn.clicked.connect(self._clear_finished)
        queue_buttons.addWidget(self.start_btn)
        queue_buttons.addWidget(self.stop_btn)
        queue_buttons.addStretch(1)
        queue_buttons.addWidget(self.remove_btn)
        queue_buttons.addWidget(self.clear_queue_btn)
        queue_layout.addLayout(queue_buttons)
        layout.addWidget(queue_group, 2)

        # Progress / status
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("Ready.")
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status_label)

        self.ffmpeg_label = QLabel("ffmpeg: checking...")
        self.ffmpeg_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.ffmpeg_label.setStyleSheet("color: #555;")
        layout.addWidget(self.ffmpeg_label)

        # Log + settings
        log_row = QHBoxLayout()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Download log will appear here.")
        self.log_view.setMaximumBlockCount(2000)
        log_row.addWidget(self.log_view, 1)
        layout.addLayout(log_row, 1)

        settings_row = QHBoxLayout()
        self.settings_btn = QPushButton("Settings...")
        self.settings_btn.clicked.connect(self._open_settings)
        settings_row.addStretch(1)
        settings_row.addWidget(self.settings_btn)
        layout.addLayout(settings_row)

        return tab

    @Slot(bool)
    def _toggle_advanced(self, expanded: bool) -> None:
        self.advanced_widget.setVisible(expanded)
        self.advanced_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)

    def _build_history_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.history_table = QTableWidget(0, 4)
        self.history_table.setHorizontalHeaderLabels(["Date", "Title", "Mode", "Location"])
        self.history_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.history_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        for col in (0, 2):
            self.history_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.history_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.doubleClicked.connect(lambda *_: self._open_selected_history())
        layout.addWidget(self.history_table, 1)

        buttons = QHBoxLayout()
        self.open_history_btn = QPushButton("Open")
        self.open_history_btn.clicked.connect(self._open_selected_history)
        self.reveal_history_btn = QPushButton("Show in Finder")
        self.reveal_history_btn.clicked.connect(self._reveal_selected_history)
        self.clear_history_btn = QPushButton("Clear history")
        self.clear_history_btn.clicked.connect(self._clear_history)
        buttons.addWidget(self.open_history_btn)
        buttons.addWidget(self.reveal_history_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.clear_history_btn)
        layout.addLayout(buttons)

        return tab

    # ================================================================ settings
    def _load_settings_into_ui(self) -> None:
        self.dir_edit.setText(self._settings.download_dir)
        idx = self.mode_combo.findData(self._settings.mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self._rebuild_quality_options()
        qidx = self.quality_combo.findText(self._settings.quality)
        if qidx >= 0:
            self.quality_combo.setCurrentIndex(qidx)

        self._container_choices = {
            "video": self._settings.video_container,
            "audio": self._settings.audio_container,
        }
        self._rebuild_container_options()

        preset = self._settings.filename_preset
        pidx = self.filename_preset_combo.findText(preset)
        if pidx < 0:
            pidx = self.filename_preset_combo.findText("Custom...")
        self.filename_preset_combo.setCurrentIndex(pidx)
        self.filename_edit.setText(self._settings.filename_template or DEFAULT_FILENAME_TEMPLATE)
        preset_template = FILENAME_PRESETS.get(self.filename_preset_combo.currentText())
        if preset_template is not None and self.filename_edit.text() != preset_template:
            self.filename_preset_combo.setCurrentText("Custom...")
        self._on_filename_preset_changed()

        qidx2 = self.audio_quality_combo.findData(self._settings.audio_quality)
        if qidx2 >= 0:
            self.audio_quality_combo.setCurrentIndex(qidx2)
        self.keep_original_check.setChecked(bool(self._settings.keep_original))
        cidx = self.video_codec_combo.findData(self._settings.video_codec)
        if cidx >= 0:
            self.video_codec_combo.setCurrentIndex(cidx)
        self.embed_metadata_check.setChecked(bool(self._settings.embed_metadata))
        self._update_audio_widgets()

    def _save_settings_from_ui(self) -> None:
        self._settings = AppSettings(
            download_dir=self.dir_edit.text().strip() or str(Path.home() / "Downloads"),
            mode=str(self.mode_combo.currentData() or "video"),
            quality=self.quality_combo.currentText() or "Best",
            filename_preset=self.filename_preset_combo.currentText() or "Title [ID]",
            filename_template=self.filename_edit.text().strip() or DEFAULT_FILENAME_TEMPLATE,
            video_container=self._container_choices.get("video", "auto"),
            audio_container=self._container_choices.get("audio", "m4a"),
            audio_quality=str(self.audio_quality_combo.currentData() or "Best"),
            keep_original=self.keep_original_check.isChecked(),
            video_codec=str(self.video_codec_combo.currentData() or "auto"),
            embed_metadata=self.embed_metadata_check.isChecked(),
            last_preset=self.preset_combo.currentText() or "",
        )
        save_settings(self._settings)

    # ============================================================== option UI
    def _rebuild_quality_options(self) -> None:
        current = self.quality_combo.currentText()
        mode = str(self.mode_combo.currentData() or "video")
        self.quality_combo.blockSignals(True)
        self.quality_combo.clear()
        if mode == "audio":
            self.quality_combo.addItems(["Best"])
        else:
            self.quality_combo.addItems(list(VIDEO_QUALITIES))
        idx = self.quality_combo.findText(current)
        if idx >= 0:
            self.quality_combo.setCurrentIndex(idx)
        self.quality_combo.blockSignals(False)

    def _rebuild_container_options(self) -> None:
        mode = str(self.mode_combo.currentData() or "video")
        preferred = self._container_choices.get(mode)
        self.container_combo.blockSignals(True)
        self.container_combo.clear()
        if mode == "audio":
            labels = {
                "m4a": "M4A (AAC)",
                "mp3": "MP3",
                "opus": "Opus",
                "flac": "FLAC",
                "wav": "WAV",
                "best": "Keep best (no conversion)",
            }
            for value in AUDIO_CONTAINERS:
                self.container_combo.addItem(labels.get(value, value.upper()), value)
        else:
            labels = {"auto": "Auto (MP4)", "mp4": "MP4", "mkv": "MKV", "webm": "WebM"}
            for value in VIDEO_CONTAINERS:
                self.container_combo.addItem(labels.get(value, value.upper()), value)
        idx = self.container_combo.findData(preferred)
        if idx < 0:
            idx = 0
        self.container_combo.setCurrentIndex(idx)
        self.container_combo.blockSignals(False)
        value = self.container_combo.currentData()
        if value:
            self._container_choices[mode] = str(value)
        self._update_audio_widgets()

    @Slot()
    def _on_filename_preset_changed(self) -> None:
        preset = self.filename_preset_combo.currentText()
        if preset == "Custom...":
            self.filename_edit.setEnabled(True)
            return
        template = FILENAME_PRESETS.get(preset)
        if template:
            self.filename_edit.setText(template)
        self.filename_edit.setEnabled(False)

    @Slot()
    def _on_container_changed(self) -> None:
        mode = str(self.mode_combo.currentData() or "video")
        value = self.container_combo.currentData()
        if value:
            self._container_choices[mode] = str(value)
        self._update_audio_widgets()

    @Slot()
    def _update_audio_widgets(self) -> None:
        is_audio = str(self.mode_combo.currentData() or "video") == "audio"
        codec = str(self.container_combo.currentData() or "")
        self.audio_quality_label.setVisible(is_audio)
        self.audio_quality_combo.setVisible(is_audio)
        self.keep_original_check.setVisible(is_audio)
        self.video_codec_label.setVisible(not is_audio)
        self.video_codec_combo.setVisible(not is_audio)
        self.audio_quality_combo.setEnabled(is_audio and codec not in {"best", "flac"})
        self.keep_original_check.setEnabled(is_audio and codec != "best")
        self._update_audio_hint()

    @Slot()
    def _update_audio_hint(self) -> None:
        is_audio = str(self.mode_combo.currentData() or "video") == "audio"
        if not is_audio:
            self.audio_hint_label.setVisible(False)
            return

        codec = str(self.container_combo.currentData() or "")
        selected = self.audio_quality_combo.currentData()
        current_url = self.url_edit.text().strip()
        info = self._probe_info if (self._probe_info and self._probe_url == current_url) else None
        abr = info.get("max_abr") if info else None
        source_codec = (info or {}).get("codec") or ""

        text = ""
        color = "#555"
        if codec == "best":
            text = "Keeping the best original audio stream – bitrate/quality settings are ignored."
        elif codec == "flac":
            text = "FLAC is lossless – the bitrate setting is ignored."
        elif self._probe_thread is not None and self._probe_url == current_url:
            text = "Checking source audio bitrate..."
        elif abr:
            text = f"ℹ️ Source audio: up to {abr:.0f} kbps" + (f" ({source_codec})" if source_codec else "") + "."
            if selected not in (None, "Best"):
                chosen = int(selected)
                if chosen > abr:
                    text += (
                        f" ⚠ {chosen} kbps is higher than the source – re-encoding "
                        "won't improve quality."
                    )
                    color = "#b35900"
                else:
                    text += " ✓"
        elif selected not in (None, "Best") and int(selected) >= 192:
            text = (
                "ℹ️ YouTube audio is usually ~130 kbps – 192/320 kbps only re-encodes "
                "and won't improve quality."
            )
            color = "#b35900"

        self.audio_hint_label.setText(text)
        self.audio_hint_label.setStyleSheet(f"color: {color};")
        self.audio_hint_label.setVisible(bool(text))

    @Slot()
    def _on_mode_changed(self) -> None:
        self._rebuild_quality_options()
        self._rebuild_container_options()
        self._maybe_probe_url()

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
        if text:
            self.log_view.appendPlainText(text)

    def _refresh_ffmpeg_status(self) -> None:
        status = find_ffmpeg()
        if status.ffmpeg_path:
            self.ffmpeg_label.setText(f"ffmpeg: found ({status.source})")
            self.ffmpeg_label.setToolTip(status.ffmpeg_path)
        else:
            self.ffmpeg_label.setText("ffmpeg: not installed – required for audio and metadata (Settings...)")
            self.ffmpeg_label.setToolTip(f"Managed install folder: {status.managed_dir}")

    def _resolve_ffmpeg_location(self) -> str | None:
        status = find_ffmpeg()
        if not status.ffmpeg_path:
            return None
        return str(Path(status.ffmpeg_path).parent)

    # =================================================================== probe
    @Slot()
    def _maybe_probe_url(self) -> None:
        if str(self.mode_combo.currentData() or "video") != "audio":
            return
        url = self.url_edit.text().strip()
        if not url or url == self._probe_url or self._probe_thread is not None:
            return
        self._start_probe(url)

    def _start_probe(self, url: str) -> None:
        self._probe_url = url
        self._probe_info = None
        self._probe_error = ""
        self._update_audio_hint()

        self._probe_thread = QThread(self)
        self._probe_worker = ProbeWorker(url)
        self._probe_worker.moveToThread(self._probe_thread)
        self._probe_thread.started.connect(self._probe_worker.run)
        self._probe_worker.result.connect(self._on_probe_result)
        self._probe_worker.error.connect(self._on_probe_error)
        self._probe_worker.finished.connect(self._probe_thread.quit)
        self._probe_thread.finished.connect(self._cleanup_probe)
        self._probe_thread.start()

    @Slot(dict)
    def _on_probe_result(self, payload: dict) -> None:
        if payload.get("url") == self.url_edit.text().strip():
            self._probe_info = payload
        self._update_audio_hint()

    @Slot(str)
    def _on_probe_error(self, message: str) -> None:
        self._probe_error = message
        self._append_log(f"Could not check source audio bitrate: {message}")
        self._update_audio_hint()

    @Slot()
    def _cleanup_probe(self) -> None:
        if self._probe_worker is not None:
            self._probe_worker.deleteLater()
        if self._probe_thread is not None:
            self._probe_thread.deleteLater()
        self._probe_worker = None
        self._probe_thread = None
        self._update_audio_hint()

    # =================================================================== queue
    def _current_options(self) -> dict:
        mode = str(self.mode_combo.currentData() or "video")
        return {
            "mode": mode,
            "quality": self.quality_combo.currentText() or "Best",
            "output_dir": self.dir_edit.text().strip(),
            "filename_preset": self.filename_preset_combo.currentText(),
            "filename_template": self.filename_edit.text().strip() or DEFAULT_FILENAME_TEMPLATE,
            "video_container": self._container_choices.get("video", "auto"),
            "audio_container": self._container_choices.get("audio", "m4a"),
            "audio_quality": str(self.audio_quality_combo.currentData() or "Best"),
            "keep_original": self.keep_original_check.isChecked(),
            "video_codec": str(self.video_codec_combo.currentData() or "auto"),
            "embed_metadata": self.embed_metadata_check.isChecked(),
            "playlist": self.playlist_check.isChecked(),
            "playlist_items": self.playlist_items_edit.text().strip(),
        }

    def _preset_options(self) -> dict:
        opts = self._current_options()
        for key in ("output_dir", "playlist", "playlist_items"):
            opts.pop(key, None)
        return opts

    def _request_from_item(self, item: QueueItem) -> DownloadRequest:
        o = item.options
        mode = str(o.get("mode") or "video")
        container = o.get("audio_container") if mode == "audio" else o.get("video_container")
        return DownloadRequest(
            url=item.url,
            output_dir=str(o.get("output_dir") or self.dir_edit.text().strip()),
            mode=mode,
            quality=str(o.get("quality") or "Best"),
            ffmpeg_location=self._resolve_ffmpeg_location(),
            filename_template=str(o.get("filename_template") or DEFAULT_FILENAME_TEMPLATE),
            container=str(container or ("m4a" if mode == "audio" else "auto")),
            audio_quality=str(o.get("audio_quality") or "Best"),
            keep_original=bool(o.get("keep_original")),
            video_codec=str(o.get("video_codec") or "auto"),
            embed_metadata=bool(o.get("embed_metadata")),
            playlist=bool(o.get("playlist")),
            playlist_items=str(o.get("playlist_items") or "") or None,
        )

    @Slot()
    def _add_to_queue(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Please paste a video/audio URL.")
            return
        if not self.dir_edit.text().strip():
            QMessageBox.warning(self, "Missing folder", "Please choose a download folder.")
            return
        item = self._queue.add(url, self._current_options())
        self._queue.save()
        self._refresh_queue_table()
        self.url_edit.clear()
        self._append_log(f"Added to queue: {item.url}")

    def _selected_queue_ids(self) -> list[str]:
        ids: list[str] = []
        for index in self.queue_table.selectionModel().selectedRows():
            cell = self.queue_table.item(index.row(), 0)
            if cell is not None:
                item_id = cell.data(Qt.UserRole)
                if item_id:
                    ids.append(str(item_id))
        return ids

    @Slot()
    def _remove_selected(self) -> None:
        removed = 0
        for item_id in self._selected_queue_ids():
            if self._queue.remove(item_id):
                removed += 1
        if removed:
            self._queue.save()
            self._refresh_queue_table()

    @Slot()
    def _clear_finished(self) -> None:
        if self._queue.clear_finished():
            self._queue.save()
            self._refresh_queue_table()

    def _refresh_queue_table(self) -> None:
        self.queue_table.setRowCount(len(self._queue.items))
        for row, item in enumerate(self._queue.items):
            title = item.title or item.url
            title_cell = QTableWidgetItem(title)
            title_cell.setData(Qt.UserRole, item.id)
            title_cell.setToolTip(item.url)
            self.queue_table.setItem(row, 0, title_cell)

            mode_cell = QTableWidgetItem(str(item.options.get("mode") or "video").capitalize())
            self.queue_table.setItem(row, 1, mode_cell)

            status_text = _STATUS_LABELS.get(item.status, item.status)
            if item.status == STATUS_ERROR and item.error:
                status_text = "Error"
            status_cell = QTableWidgetItem(status_text)
            if item.error:
                status_cell.setToolTip(item.error)
            self.queue_table.setItem(row, 2, status_cell)

            self.queue_table.setItem(row, 3, QTableWidgetItem(f"{item.progress:.0f}%"))

        self._update_queue_buttons()

    def _update_queue_row(self, item_id: str) -> None:
        item = self._queue.find(item_id)
        if item is None:
            return
        for row in range(self.queue_table.rowCount()):
            cell = self.queue_table.item(row, 0)
            if cell is None or cell.data(Qt.UserRole) != item_id:
                continue
            cell.setText(item.title or item.url)
            status_cell = self.queue_table.item(row, 2)
            if status_cell is not None:
                status_cell.setText(_STATUS_LABELS.get(item.status, item.status))
            progress_cell = self.queue_table.item(row, 3)
            if progress_cell is not None:
                progress_cell.setText(f"{item.progress:.0f}%")
            return

    def _update_queue_buttons(self) -> None:
        self.start_btn.setEnabled(not self._queue_running and self._queue.pending_count() > 0)
        self.stop_btn.setEnabled(self._queue_running)

    @Slot()
    def _start_queue(self) -> None:
        if self._queue_running:
            return
        if self._queue.pending_count() == 0:
            QMessageBox.information(self, "Queue", "Add a URL to the queue first.")
            return
        self._save_settings_from_ui()
        self._queue_running = True
        self._update_queue_buttons()
        self._start_next_item()

    @Slot()
    def _stop_queue(self) -> None:
        self._queue_running = False
        if self._worker is not None:
            self._append_log("Cancelling current download...")
            self._worker.cancel()
        self._update_queue_buttons()

    def _start_next_item(self) -> None:
        if not self._queue_running:
            return
        item = self._queue.next_pending()
        if item is None:
            self._queue_running = False
            self._queue.save()
            self._refresh_queue_table()
            self._on_queue_idle()
            return

        self._current_item_id = item.id
        self._queue.save()
        self._refresh_queue_table()

        req = self._request_from_item(item)
        if ffmpeg_required_for_request(req.mode, req.embed_metadata) and not find_ffmpeg().ffmpeg_path:
            res = QMessageBox.question(
                self,
                "ffmpeg required",
                "Audio downloads require ffmpeg, which was not found.\n\n"
                "Open Settings to install it now?",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes,
            )
            if res == QMessageBox.Cancel:
                self._queue.mark_cancelled(item.id)
                self._queue_running = False
                self._queue.save()
                self._refresh_queue_table()
                return
            if res == QMessageBox.Yes:
                self._open_settings()
                if not find_ffmpeg().ffmpeg_path:
                    self._queue.mark_error(item.id, "ffmpeg is required for audio downloads")
                    self._queue.save()
                    self._refresh_queue_table()
                    self._start_next_item()
                    return

        self.log_view.clear()
        self.progress_bar.setValue(0)
        self.status_label.setText(f"Starting: {item.url}")
        self._append_log(f"Mode: {req.mode} | Quality: {req.quality}")
        self._append_log(f"Output: {req.output_dir}")
        if req.playlist:
            self._append_log("Playlist mode: downloading all matching items.")
        self._start_download(req)

    def _on_queue_idle(self) -> None:
        done = sum(1 for i in self._queue.items if i.status == STATUS_DONE)
        errors = sum(1 for i in self._queue.items if i.status == STATUS_ERROR)
        cancelled = sum(1 for i in self._queue.items if i.status == STATUS_CANCELLED)
        self.status_label.setText(
            f"Queue finished – {done} done, {errors} failed, {cancelled} cancelled."
        )
        if errors:
            QMessageBox.warning(
                self,
                "Queue finished",
                f"{errors} item(s) failed. See the queue status and log for details.",
            )

    # ================================================================ download
    def _start_download(self, req: DownloadRequest) -> None:
        if self._thread is not None:
            return

        self._thread = QThread(self)
        self._worker = DownloadWorker(req)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.started.connect(self._on_worker_started)
        self._worker.log.connect(self._append_log)
        self._worker.progress.connect(self._on_progress)
        self._worker.file_saved.connect(self._on_file_saved)
        self._worker.finished.connect(self._on_finished)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)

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

        item_id = self._current_item_id
        if item_id is not None:
            if isinstance(percent, (int, float)):
                self._queue.update_progress(item_id, float(percent), title)
            elif title:
                item = self._queue.find(item_id)
                if item is not None:
                    item.title = title
            self._update_queue_row(item_id)

        if status == "downloading":
            pct_s = f"{percent:.1f}%" if isinstance(percent, (int, float)) else "..."
            speed = payload.get("speed")
            eta = payload.get("eta")
            speed_s = f"{speed / 1024 / 1024:.2f} MB/s" if isinstance(speed, (int, float)) and speed > 0 else "-"
            eta_s = f"{int(eta)}s" if isinstance(eta, (int, float)) and eta >= 0 else "-"
            playlist_index = payload.get("playlist_index")
            n_entries = payload.get("n_entries")
            item_s = f" [item {playlist_index}/{n_entries}]" if playlist_index and n_entries else ""
            name = f" — {title}" if title else ""
            self.status_label.setText(f"Downloading{item_s} {pct_s} ({speed_s}, ETA {eta_s}){name}")
        elif status == "finished":
            self.status_label.setText("Download finished. Processing...")

    @Slot(str)
    def _on_file_saved(self, path: str) -> None:
        if any(e.path == path for e in self._history.entries):
            return
        title = Path(path).stem
        url = ""
        mode = "video"
        item = self._queue.find(self._current_item_id) if self._current_item_id else None
        if item is not None:
            url = item.url
            mode = str(item.options.get("mode") or "video")
            title = item.title or title
        self._history.add(HistoryEntry(title=title, path=path, url=url, mode=mode))
        self._refresh_history_table()

    @Slot(dict)
    def _on_finished(self, result: dict) -> None:
        status = result.get("status")
        item_id = self._current_item_id
        self._current_item_id = None

        if item_id is not None:
            if status == "success":
                self._queue.mark_done(item_id)
            elif status == "cancelled":
                self._queue.mark_cancelled(item_id)
            else:
                self._queue.mark_error(item_id, str(result.get("error") or "Unknown error"))
            self._queue.save()
            self._refresh_queue_table()

        if status == "success":
            self.progress_bar.setValue(100)
            self.status_label.setText("Done.")
            self._append_log("Completed successfully.")
        elif status == "cancelled":
            self.status_label.setText("Cancelled.")
            self._append_log("Cancelled.")
        else:
            err = result.get("error") or "Unknown error"
            self.status_label.setText("Error.")
            self._append_log(f"Error: {err}")

    @Slot()
    def _cleanup_thread(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
        if self._thread is not None:
            self._thread.deleteLater()
        self._worker = None
        self._thread = None
        self._refresh_ffmpeg_status()
        if self._queue_running:
            self._start_next_item()
        else:
            self._update_queue_buttons()

    # ================================================================= presets
    def _refresh_presets_combo(self, select: str | None = None) -> None:
        names = self._presets.names()
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItems(names)
        if select:
            idx = self.preset_combo.findText(select)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

    @Slot()
    def _apply_preset(self) -> None:
        name = self.preset_combo.currentText()
        options = self._presets.get(name)
        if options:
            self._apply_options(options)
            self._append_log(f"Applied preset: {name}")

    def _apply_options(self, options: dict) -> None:
        mode = options.get("mode")
        if mode in ("video", "audio"):
            idx = self.mode_combo.findData(mode)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)

        quality = options.get("quality")
        if quality:
            idx = self.quality_combo.findText(str(quality))
            if idx >= 0:
                self.quality_combo.setCurrentIndex(idx)

        if "video_container" in options:
            self._container_choices["video"] = str(options["video_container"])
        if "audio_container" in options:
            self._container_choices["audio"] = str(options["audio_container"])
        self._rebuild_container_options()

        preset = options.get("filename_preset")
        if preset:
            idx = self.filename_preset_combo.findText(str(preset))
            if idx >= 0:
                self.filename_preset_combo.setCurrentIndex(idx)
        template = options.get("filename_template")
        if template:
            self.filename_edit.setText(str(template))
            current_preset = self.filename_preset_combo.currentText()
            if current_preset != "Custom..." and FILENAME_PRESETS.get(current_preset) != template:
                self.filename_preset_combo.setCurrentText("Custom...")
        self._on_filename_preset_changed()

        if "audio_quality" in options:
            idx = self.audio_quality_combo.findData(str(options["audio_quality"]))
            if idx >= 0:
                self.audio_quality_combo.setCurrentIndex(idx)
        if "keep_original" in options:
            self.keep_original_check.setChecked(bool(options["keep_original"]))
        if "video_codec" in options:
            idx = self.video_codec_combo.findData(str(options["video_codec"]))
            if idx >= 0:
                self.video_codec_combo.setCurrentIndex(idx)
        if "embed_metadata" in options:
            self.embed_metadata_check.setChecked(bool(options["embed_metadata"]))
        self._update_audio_widgets()

    @Slot()
    def _save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
        name = (name or "").strip()
        if not ok or not name:
            return
        existing = self._presets.get(name)
        if self._presets.is_builtin(name) and name not in self._presets.user_presets:
            QMessageBox.warning(
                self,
                "Preset name",
                f"“{name}” is a built-in preset name. Please choose a different name.",
            )
            return
        if existing is not None:
            res = QMessageBox.question(
                self,
                "Overwrite preset",
                f"A preset named “{name}” already exists. Overwrite it?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if res != QMessageBox.Yes:
                return
        self._presets.save_preset(name, self._preset_options())
        self._refresh_presets_combo(name)
        self._append_log(f"Saved preset: {name}")

    @Slot()
    def _delete_preset(self) -> None:
        name = self.preset_combo.currentText()
        if not name:
            return
        if self._presets.is_builtin(name) and name not in self._presets.user_presets:
            QMessageBox.information(self, "Preset", "Built-in presets cannot be deleted.")
            return
        res = QMessageBox.question(
            self,
            "Delete preset",
            f"Delete preset “{name}”?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if res != QMessageBox.Yes:
            return
        if self._presets.delete(name):
            self._refresh_presets_combo()
            self._append_log(f"Deleted preset: {name}")

    # ================================================================= history
    def _refresh_history_table(self) -> None:
        entries = self._history.entries
        self.history_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            date = datetime.fromtimestamp(entry.timestamp).strftime("%Y-%m-%d %H:%M")
            date_cell = QTableWidgetItem(date)
            date_cell.setData(Qt.UserRole, entry.path)
            self.history_table.setItem(row, 0, date_cell)
            self.history_table.setItem(row, 1, QTableWidgetItem(entry.title or Path(entry.path).stem))
            self.history_table.setItem(row, 2, QTableWidgetItem(entry.mode.capitalize()))
            path_cell = QTableWidgetItem(entry.path)
            path_cell.setToolTip(entry.url or entry.path)
            self.history_table.setItem(row, 3, path_cell)

    def _selected_history_paths(self) -> list[str]:
        paths: list[str] = []
        for index in self.history_table.selectionModel().selectedRows():
            cell = self.history_table.item(index.row(), 0)
            if cell is not None and cell.data(Qt.UserRole):
                paths.append(str(cell.data(Qt.UserRole)))
        return paths

    @Slot()
    def _open_selected_history(self) -> None:
        for path in self._selected_history_paths():
            p = Path(path)
            if not p.exists():
                QMessageBox.warning(self, "Missing file", f"File no longer exists:\n{p}")
                continue
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    @Slot()
    def _reveal_selected_history(self) -> None:
        for path in self._selected_history_paths():
            p = Path(path)
            if platform.system() == "Darwin" and p.exists():
                subprocess.run(["open", "-R", str(p)], check=False)
            elif platform.system() == "Windows" and p.exists():
                subprocess.run(["explorer", "/select,", str(p)], check=False)
            else:
                folder = p.parent if p.parent.exists() else Path.home()
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    @Slot()
    def _clear_history(self) -> None:
        if not self._history.entries:
            return
        res = QMessageBox.question(
            self,
            "Clear history",
            "Clear the download history? (Files are not deleted.)",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if res != QMessageBox.Yes:
            return
        self._history.clear()
        self._refresh_history_table()

    # =================================================================== close
    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._queue_running = False
        if self._worker is not None:
            try:
                self._worker.cancel()
            except Exception:
                pass
        if self._thread is not None and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(1500)
        if self._probe_thread is not None and self._probe_thread.isRunning():
            self._probe_thread.quit()
            self._probe_thread.wait(10000)
        self._queue.save()
        self._save_settings_from_ui()
        super().closeEvent(event)
