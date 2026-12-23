from __future__ import annotations

import platform
import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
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
    QScrollArea,
    QSpinBox,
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
    BROWSERS,
    DEFAULT_FILENAME_TEMPLATE,
    FILENAME_PRESETS,
    FOLDER_PRESETS,
    VIDEO_CODECS,
    VIDEO_CONTAINERS,
    VIDEO_QUALITIES,
)
from ..core.paths import data_file
from ..core.presets import PresetStore
from ..core.progress import overall_progress, queue_progress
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
from .template_builder import TemplateBuilderDialog, preview_template


class _DownloadContext(QObject):
    """Per-item QObject that keeps cross-thread connections queued to the UI thread."""

    def __init__(self, window, item_id: str, thread: QThread, worker: DownloadWorker) -> None:
        super().__init__(window)
        self._window = window
        self._item_id = item_id
        self._thread = thread
        self._worker = worker

    @Slot()
    def on_thread_finished(self) -> None:
        self._window._on_worker_thread_finished(self._item_id, self._thread, self._worker)
        self.deleteLater()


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
        self.setAcceptDrops(True)

        self._settings = load_settings()
        self._container_choices = {
            "video": self._settings.video_container,
            "audio": self._settings.audio_container,
        }
        self._dir_choices = {
            "video": self._settings.download_dir_video or self._settings.download_dir,
            "audio": self._settings.download_dir_audio or self._settings.download_dir,
        }
        self._last_mode = self._settings.mode

        # Active download workers: item id -> (thread, worker)
        self._workers: dict[str, tuple[QThread, DownloadWorker]] = {}
        self._worker_contexts: dict[str, _DownloadContext] = {}
        self._active_rows: dict[str, dict] = {}

        # Queue state
        self._queue = QueueManager.load()
        self._queue_running = False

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

        advanced_content = QWidget()
        advanced_layout = QVBoxLayout(advanced_content)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(8)

        self.advanced_tabs = QTabWidget()
        advanced_layout.addWidget(self.advanced_tabs)

        naming_page = QWidget()
        naming_layout = QVBoxLayout(naming_page)
        naming_layout.setContentsMargins(8, 8, 8, 8)
        naming_layout.setSpacing(8)
        self.advanced_tabs.addTab(naming_page, "Naming")

        extras_page = QWidget()
        extras_layout = QVBoxLayout(extras_page)
        extras_layout.setContentsMargins(8, 8, 8, 8)
        extras_layout.setSpacing(8)
        self.advanced_tabs.addTab(extras_page, "Extras")

        network_page = QWidget()
        network_layout = QVBoxLayout(network_page)
        network_layout.setContentsMargins(8, 8, 8, 8)
        network_layout.setSpacing(8)
        self.advanced_tabs.addTab(network_page, "Network")

        presets_page = QWidget()
        presets_layout = QVBoxLayout(presets_page)
        presets_layout.setContentsMargins(8, 8, 8, 8)
        presets_layout.setSpacing(8)
        self.advanced_tabs.addTab(presets_page, "Presets")

        # ---- Save location ------------------------------------------------
        save_group = QGroupBox("Save location")
        save_grid = QGridLayout(save_group)
        save_grid.setHorizontalSpacing(10)
        save_grid.setVerticalSpacing(8)

        save_grid.addWidget(QLabel("Folder template:"), 0, 0)
        self.folder_preset_combo = QComboBox()
        for name in FOLDER_PRESETS:
            self.folder_preset_combo.addItem(name)
        self.folder_preset_combo.addItem("Custom...")
        self.folder_preset_combo.currentTextChanged.connect(self._on_folder_preset_changed)
        save_grid.addWidget(self.folder_preset_combo, 0, 1)
        self.folder_template_edit = QLineEdit()
        self.folder_template_edit.setPlaceholderText(
            "Optional subfolders, e.g. %(uploader)s/%(upload_date>%Y)s"
        )
        self.folder_template_edit.textChanged.connect(self._update_folder_preview)
        save_grid.addWidget(self.folder_template_edit, 0, 2)
        self.folder_builder_btn = QPushButton("Builder...")
        self.folder_builder_btn.clicked.connect(self._browse_folder_template)
        save_grid.addWidget(self.folder_builder_btn, 0, 3)

        self.folder_preview_label = QLabel("")
        self.folder_preview_label.setWordWrap(True)
        self.folder_preview_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.folder_preview_label.setStyleSheet("color: #555;")
        save_grid.addWidget(self.folder_preview_label, 1, 0, 1, 4)

        self.ask_folder_check = QCheckBox("Ask for folder for each download")
        save_grid.addWidget(self.ask_folder_check, 2, 0, 1, 4)
        naming_layout.addWidget(save_group)

        # ---- Output file ---------------------------------------------------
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
        out_grid.addWidget(self.filename_edit, 0, 2)
        self.filename_builder_btn = QPushButton("Builder...")
        self.filename_builder_btn.clicked.connect(self._browse_filename_template)
        out_grid.addWidget(self.filename_builder_btn, 0, 3)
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
        out_grid.addWidget(self.audio_hint_label, 2, 0, 1, 5)
        naming_layout.addWidget(output_group)

        # ---- Extras --------------------------------------------------------
        extras_group = QGroupBox("Extras")
        extras_grid = QGridLayout(extras_group)
        extras_grid.setHorizontalSpacing(10)
        extras_grid.setVerticalSpacing(8)

        self.embed_metadata_check = QCheckBox("Embed metadata")
        self.embed_metadata_check.setToolTip(
            "Embed title, artist, date and description into the downloaded file (requires ffmpeg)."
        )
        self.embed_metadata_check.toggled.connect(self._on_embed_metadata_toggled)
        extras_grid.addWidget(self.embed_metadata_check, 0, 0, 1, 2)

        self.embed_thumbnail_check = QCheckBox("Embed thumbnail")
        self.embed_thumbnail_check.setToolTip(
            "Use the video thumbnail as cover art (requires ffmpeg and mutagen)."
        )
        extras_grid.addWidget(self.embed_thumbnail_check, 0, 2, 1, 2)

        self.write_subs_check = QCheckBox("Download subtitles")
        extras_grid.addWidget(self.write_subs_check, 1, 0)
        self.embed_subs_check = QCheckBox("Embed subtitles")
        extras_grid.addWidget(self.embed_subs_check, 1, 1)
        extras_grid.addWidget(QLabel("Subtitle languages:"), 1, 2)
        self.sub_langs_edit = QLineEdit("en")
        self.sub_langs_edit.setPlaceholderText("en, pl or all")
        extras_grid.addWidget(self.sub_langs_edit, 1, 3)
        self.sub_auto_check = QCheckBox("Include auto-generated")
        self.sub_auto_check.setChecked(True)
        extras_grid.addWidget(self.sub_auto_check, 1, 4)

        self.sponsorblock_check = QCheckBox("SponsorBlock")
        self.sponsorblock_check.setToolTip(
            "Skip or mark sponsor/intro/outro segments using the SponsorBlock API."
        )
        extras_grid.addWidget(self.sponsorblock_check, 2, 0)
        self.sponsorblock_categories_edit = QLineEdit("sponsor")
        self.sponsorblock_categories_edit.setPlaceholderText("sponsor, intro, outro...")
        self.sponsorblock_categories_edit.setEnabled(False)
        extras_grid.addWidget(self.sponsorblock_categories_edit, 2, 1, 1, 2)
        self.sponsorblock_action_combo = QComboBox()
        self.sponsorblock_action_combo.addItem("Remove segments", "remove")
        self.sponsorblock_action_combo.addItem("Mark as chapters", "mark")
        self.sponsorblock_action_combo.setEnabled(False)
        extras_grid.addWidget(self.sponsorblock_action_combo, 2, 3)
        self.sponsorblock_check.toggled.connect(self.sponsorblock_categories_edit.setEnabled)
        self.sponsorblock_check.toggled.connect(self.sponsorblock_action_combo.setEnabled)

        extras_grid.addWidget(QLabel("Title override:"), 3, 0)
        self.metadata_title_edit = QLineEdit()
        self.metadata_title_edit.setPlaceholderText("auto (video title)")
        extras_grid.addWidget(self.metadata_title_edit, 3, 1)
        extras_grid.addWidget(QLabel("Artist override:"), 3, 2)
        self.metadata_artist_edit = QLineEdit()
        self.metadata_artist_edit.setPlaceholderText("auto (channel)")
        extras_grid.addWidget(self.metadata_artist_edit, 3, 3)
        extras_grid.addWidget(QLabel("Album override:"), 3, 4)
        self.metadata_album_edit = QLineEdit()
        self.metadata_album_edit.setPlaceholderText("auto")
        extras_grid.addWidget(self.metadata_album_edit, 3, 5)

        self.embed_chapters_check = QCheckBox("Add chapters")
        self.embed_chapters_check.setChecked(False)
        self.embed_chapters_check.setToolTip("Write the video chapters into the file (requires ffmpeg).")
        extras_grid.addWidget(self.embed_chapters_check, 4, 0)
        self.split_chapters_check = QCheckBox("Split into chapter files")
        self.split_chapters_check.setToolTip(
            "Create one file per chapter. Requires chapters (YouTube or SponsorBlock)."
        )
        extras_grid.addWidget(self.split_chapters_check, 4, 1, 1, 2)

        extras_layout.addWidget(extras_group)

        # ---- Network -------------------------------------------------------
        network_group = QGroupBox("Network")
        net_grid = QGridLayout(network_group)
        net_grid.setHorizontalSpacing(10)
        net_grid.setVerticalSpacing(8)

        net_grid.addWidget(QLabel("Cookies from browser:"), 0, 0)
        self.cookies_browser_combo = QComboBox()
        browser_labels = {
            "": "None",
            "safari": "Safari",
            "chrome": "Chrome",
            "firefox": "Firefox",
            "edge": "Edge",
            "brave": "Brave",
            "chromium": "Chromium",
            "opera": "Opera",
            "vivaldi": "Vivaldi",
        }
        for value in BROWSERS:
            self.cookies_browser_combo.addItem(browser_labels.get(value, value.capitalize()), value)
        net_grid.addWidget(self.cookies_browser_combo, 0, 1)
        net_grid.addWidget(QLabel("Profile:"), 0, 2)
        self.cookies_profile_edit = QLineEdit()
        self.cookies_profile_edit.setPlaceholderText("Optional")
        net_grid.addWidget(self.cookies_profile_edit, 0, 3)

        net_grid.addWidget(QLabel("Cookies file:"), 1, 0)
        self.cookies_file_edit = QLineEdit()
        net_grid.addWidget(self.cookies_file_edit, 1, 1, 1, 2)
        self.cookies_file_browse = QPushButton("Browse...")
        self.cookies_file_browse.clicked.connect(self._browse_cookies_file)
        net_grid.addWidget(self.cookies_file_browse, 1, 3)

        net_grid.addWidget(QLabel("Proxy:"), 2, 0)
        self.proxy_edit = QLineEdit()
        self.proxy_edit.setPlaceholderText("e.g. socks5://127.0.0.1:9050")
        net_grid.addWidget(self.proxy_edit, 2, 1)
        net_grid.addWidget(QLabel("Rate limit:"), 2, 2)
        self.rate_limit_edit = QLineEdit()
        self.rate_limit_edit.setPlaceholderText("e.g. 2M")
        net_grid.addWidget(self.rate_limit_edit, 2, 3)
        network_layout.addWidget(network_group)

        # ---- Scope: single / playlist / channel ----------------------------
        scope_row = QHBoxLayout()
        scope_row.addWidget(QLabel("Scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Single item", "single")
        self.scope_combo.addItem("Entire playlist", "playlist")
        self.scope_combo.addItem("Entire channel", "channel")
        self.scope_combo.currentIndexChanged.connect(self._on_scope_changed)
        scope_row.addWidget(self.scope_combo)
        scope_row.addWidget(QLabel("Items:"))
        self.playlist_items_edit = QLineEdit()
        self.playlist_items_edit.setPlaceholderText("e.g. 1-10 (optional)")
        self.playlist_items_edit.setMaximumWidth(180)
        self.playlist_items_edit.setEnabled(False)
        scope_row.addWidget(self.playlist_items_edit)
        scope_row.addStretch(1)
        naming_layout.addLayout(scope_row)

        self.channel_group = QGroupBox("Channel options")
        channel_grid = QGridLayout(self.channel_group)
        channel_grid.setHorizontalSpacing(10)
        channel_grid.setVerticalSpacing(8)
        channel_grid.addWidget(QLabel("Max videos:"), 0, 0)
        self.channel_limit_spin = QSpinBox()
        self.channel_limit_spin.setRange(0, 100000)
        self.channel_limit_spin.setSpecialValueText("All")
        self.channel_limit_spin.setValue(0)
        channel_grid.addWidget(self.channel_limit_spin, 0, 1)
        channel_grid.addWidget(QLabel("Uploaded from:"), 0, 2)
        self.channel_date_from_edit = QLineEdit()
        self.channel_date_from_edit.setPlaceholderText("YYYY-MM-DD")
        channel_grid.addWidget(self.channel_date_from_edit, 0, 3)
        channel_grid.addWidget(QLabel("to:"), 0, 4)
        self.channel_date_to_edit = QLineEdit()
        self.channel_date_to_edit.setPlaceholderText("YYYY-MM-DD")
        channel_grid.addWidget(self.channel_date_to_edit, 0, 5)
        self.download_archive_check = QCheckBox("Skip already downloaded (archive)")
        channel_grid.addWidget(self.download_archive_check, 1, 0, 1, 3)
        self.lazy_playlist_check = QCheckBox("Lazy playlist (start immediately)")
        self.lazy_playlist_check.setChecked(True)
        channel_grid.addWidget(self.lazy_playlist_check, 1, 3, 1, 3)
        self.channel_group.setVisible(False)
        naming_layout.addWidget(self.channel_group)

        # ---- Presets -------------------------------------------------------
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
        presets_layout.addLayout(preset_row)
        presets_layout.addStretch(1)
        naming_layout.addStretch(1)
        extras_layout.addStretch(1)
        network_layout.addStretch(1)

        advanced_scroll = QScrollArea()
        advanced_scroll.setWidgetResizable(True)
        advanced_scroll.setFrameShape(QFrame.NoFrame)
        advanced_scroll.setWidget(advanced_content)
        advanced_scroll.setMaximumHeight(380)
        advanced_scroll.setVisible(False)
        self.advanced_widget = advanced_scroll
        layout.addWidget(advanced_scroll)

        # ---- Queue ---------------------------------------------------------
        queue_group = QGroupBox("Queue")
        self.queue_group = queue_group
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
        self.queue_table.itemSelectionChanged.connect(self._update_queue_action_buttons)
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
        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setToolTip("Put selected finished items back into the queue")
        self.retry_btn.clicked.connect(self._retry_selected)
        self.apply_opts_btn = QPushButton("Apply options")
        self.apply_opts_btn.setToolTip("Copy the current option panel into the selected pending items")
        self.apply_opts_btn.clicked.connect(self._apply_options_to_selected)
        self.move_up_btn = QPushButton("↑")
        self.move_up_btn.setToolTip("Move selected item up")
        self.move_up_btn.clicked.connect(lambda: self._move_selected(-1))
        self.move_down_btn = QPushButton("↓")
        self.move_down_btn.setToolTip("Move selected item down")
        self.move_down_btn.clicked.connect(lambda: self._move_selected(1))

        queue_buttons.addWidget(self.start_btn)
        queue_buttons.addWidget(self.stop_btn)
        queue_buttons.addWidget(QLabel("Parallel:"))
        self.parallel_spin = QSpinBox()
        self.parallel_spin.setRange(1, 4)
        self.parallel_spin.setValue(1)
        self.parallel_spin.setToolTip("How many queued downloads run at the same time")
        queue_buttons.addWidget(self.parallel_spin)
        queue_buttons.addWidget(self.retry_btn)
        queue_buttons.addWidget(self.apply_opts_btn)
        queue_buttons.addStretch(1)
        queue_buttons.addWidget(self.move_up_btn)
        queue_buttons.addWidget(self.move_down_btn)
        queue_buttons.addWidget(self.remove_btn)
        queue_buttons.addWidget(self.clear_queue_btn)
        queue_layout.addLayout(queue_buttons)
        layout.addWidget(queue_group, 2)

        self.active_group = QGroupBox("Active downloads")
        self.active_layout = QVBoxLayout(self.active_group)
        self.active_layout.setSpacing(6)
        self.active_group.setVisible(False)
        layout.addWidget(self.active_group)

        # ---- Progress / status ---------------------------------------------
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

        # ---- Log -----------------------------------------------------------
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Download log will appear here.")
        self.log_view.setMaximumBlockCount(2000)
        layout.addWidget(self.log_view, 1)

        settings_row = QHBoxLayout()
        self.settings_btn = QPushButton("Settings...")
        self.settings_btn.clicked.connect(self._open_settings)
        settings_row.addStretch(1)
        settings_row.addWidget(self.settings_btn)
        layout.addLayout(settings_row)

        self.add_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        self.add_shortcut.activated.connect(self._add_to_queue)
        self.add_shortcut_meta = QShortcut(QKeySequence("Meta+Return"), self)
        self.add_shortcut_meta.activated.connect(self._add_to_queue)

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
        mode = self._settings.mode
        idx = self.mode_combo.findData(mode)
        self.mode_combo.blockSignals(True)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.mode_combo.blockSignals(False)
        self._last_mode = str(self.mode_combo.currentData() or "video")
        self.dir_edit.setText(self._dir_choices.get(self._last_mode) or self._settings.download_dir)

        self._rebuild_quality_options()
        qidx = self.quality_combo.findText(self._settings.quality)
        if qidx >= 0:
            self.quality_combo.setCurrentIndex(qidx)

        self._container_choices = {
            "video": self._settings.video_container,
            "audio": self._settings.audio_container,
        }
        self._rebuild_container_options()

        self._set_filename_template(self._settings.filename_template or DEFAULT_FILENAME_TEMPLATE)
        self._set_folder_template(self._settings.folder_template)
        self.ask_folder_check.setChecked(bool(self._settings.ask_folder))

        qidx2 = self.audio_quality_combo.findData(self._settings.audio_quality)
        if qidx2 >= 0:
            self.audio_quality_combo.setCurrentIndex(qidx2)
        self.keep_original_check.setChecked(bool(self._settings.keep_original))
        cidx = self.video_codec_combo.findData(self._settings.video_codec)
        if cidx >= 0:
            self.video_codec_combo.setCurrentIndex(cidx)

        # Extras
        self.embed_metadata_check.setChecked(bool(self._settings.embed_metadata))
        self.embed_chapters_check.setChecked(bool(self._settings.embed_chapters))
        self.split_chapters_check.setChecked(bool(self._settings.split_chapters))
        self.metadata_title_edit.setText(self._settings.metadata_title)
        self.metadata_artist_edit.setText(self._settings.metadata_artist)
        self.metadata_album_edit.setText(self._settings.metadata_album)
        self.embed_thumbnail_check.setChecked(bool(self._settings.embed_thumbnail))
        self.write_subs_check.setChecked(bool(self._settings.write_subs))
        self.embed_subs_check.setChecked(bool(self._settings.embed_subs))
        self.sub_langs_edit.setText(self._settings.sub_langs or "en")
        self.sub_auto_check.setChecked(bool(self._settings.sub_auto))
        self.sponsorblock_check.setChecked(bool(self._settings.sponsorblock))
        self.sponsorblock_categories_edit.setText(self._settings.sponsorblock_categories or "sponsor")
        sidx = self.sponsorblock_action_combo.findData(self._settings.sponsorblock_action)
        if sidx >= 0:
            self.sponsorblock_action_combo.setCurrentIndex(sidx)

        # Network
        bidx = self.cookies_browser_combo.findData(self._settings.cookies_from_browser)
        if bidx >= 0:
            self.cookies_browser_combo.setCurrentIndex(bidx)
        self.cookies_profile_edit.setText(self._settings.cookies_profile)
        self.cookies_file_edit.setText(self._settings.cookies_file)
        self.proxy_edit.setText(self._settings.proxy)
        self.rate_limit_edit.setText(self._settings.rate_limit)

        self.parallel_spin.setValue(max(1, min(4, int(self._settings.parallel_downloads or 1))))

        sidx = self.scope_combo.findData(self._settings.scope)
        if sidx >= 0:
            self.scope_combo.setCurrentIndex(sidx)
        self.channel_limit_spin.setValue(max(0, int(self._settings.channel_max_videos or 0)))
        self.channel_date_from_edit.setText(self._settings.channel_date_from)
        self.channel_date_to_edit.setText(self._settings.channel_date_to)
        self.download_archive_check.setChecked(bool(self._settings.download_archive))
        self.lazy_playlist_check.setChecked(bool(self._settings.lazy_playlist))
        self._on_scope_changed()

        self._update_audio_widgets()

    def _save_settings_from_ui(self) -> None:
        mode = str(self.mode_combo.currentData() or "video")
        self._dir_choices[mode] = self.dir_edit.text().strip() or str(Path.home() / "Downloads")
        self._settings = AppSettings(
            download_dir=self._dir_choices.get(mode) or str(Path.home() / "Downloads"),
            mode=mode,
            quality=self.quality_combo.currentText() or "Best",
            filename_preset=self.filename_preset_combo.currentText() or "Title [ID]",
            filename_template=self.filename_edit.text().strip() or DEFAULT_FILENAME_TEMPLATE,
            folder_template=self.folder_template_edit.text().strip(),
            ask_folder=self.ask_folder_check.isChecked(),
            video_container=self._container_choices.get("video", "auto"),
            audio_container=self._container_choices.get("audio", "m4a"),
            audio_quality=str(self.audio_quality_combo.currentData() or "Best"),
            keep_original=self.keep_original_check.isChecked(),
            video_codec=str(self.video_codec_combo.currentData() or "auto"),
            embed_metadata=self.embed_metadata_check.isChecked(),
            embed_chapters=self.embed_chapters_check.isChecked(),
            split_chapters=self.split_chapters_check.isChecked(),
            metadata_title=self.metadata_title_edit.text().strip(),
            metadata_artist=self.metadata_artist_edit.text().strip(),
            metadata_album=self.metadata_album_edit.text().strip(),
            write_subs=self.write_subs_check.isChecked(),
            embed_subs=self.embed_subs_check.isChecked(),
            sub_langs=self.sub_langs_edit.text().strip() or "en",
            sub_auto=self.sub_auto_check.isChecked(),
            embed_thumbnail=self.embed_thumbnail_check.isChecked(),
            sponsorblock=self.sponsorblock_check.isChecked(),
            sponsorblock_categories=self.sponsorblock_categories_edit.text().strip() or "sponsor",
            sponsorblock_action=str(self.sponsorblock_action_combo.currentData() or "remove"),
            cookies_from_browser=str(self.cookies_browser_combo.currentData() or ""),
            cookies_profile=self.cookies_profile_edit.text().strip(),
            cookies_file=self.cookies_file_edit.text().strip(),
            proxy=self.proxy_edit.text().strip(),
            rate_limit=self.rate_limit_edit.text().strip(),
            download_dir_video=self._dir_choices.get("video", ""),
            download_dir_audio=self._dir_choices.get("audio", ""),
            parallel_downloads=int(self.parallel_spin.value()),
            scope=str(self.scope_combo.currentData() or "single"),
            channel_max_videos=int(self.channel_limit_spin.value()),
            channel_date_from=self.channel_date_from_edit.text().strip(),
            channel_date_to=self.channel_date_to_edit.text().strip(),
            download_archive=self.download_archive_check.isChecked(),
            lazy_playlist=self.lazy_playlist_check.isChecked(),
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

    def _set_filename_template(self, template: str) -> None:
        preset = next((name for name, tpl in FILENAME_PRESETS.items() if tpl == template), "Custom...")
        self.filename_preset_combo.blockSignals(True)
        self.filename_preset_combo.setCurrentText(preset)
        self.filename_preset_combo.blockSignals(False)
        self.filename_edit.setText(template)
        self.filename_edit.setEnabled(preset == "Custom...")

    def _set_folder_template(self, template: str) -> None:
        preset = next((name for name, tpl in FOLDER_PRESETS.items() if tpl == template), "Custom...")
        self.folder_preset_combo.blockSignals(True)
        self.folder_preset_combo.setCurrentText(preset)
        self.folder_preset_combo.blockSignals(False)
        self.folder_template_edit.setText(template)
        self.folder_template_edit.setEnabled(preset == "Custom...")
        self._update_folder_preview()

    @Slot()
    def _on_folder_preset_changed(self) -> None:
        preset = self.folder_preset_combo.currentText()
        if preset == "Custom...":
            self.folder_template_edit.setEnabled(True)
            return
        self.folder_template_edit.setText(FOLDER_PRESETS.get(preset, ""))
        self.folder_template_edit.setEnabled(False)

    @Slot()
    def _update_folder_preview(self) -> None:
        template = self.folder_template_edit.text().strip()
        if not template:
            self.folder_preview_label.setText("Preview: (no subfolders)")
            return
        self.folder_preview_label.setText(f"Preview: {preview_template(template)}")

    @Slot()
    def _browse_folder_template(self) -> None:
        dialog = TemplateBuilderDialog(self.folder_template_edit.text(), self, folder_mode=True)
        if dialog.exec():
            self._set_folder_template(dialog.template())

    @Slot()
    def _browse_filename_template(self) -> None:
        dialog = TemplateBuilderDialog(self.filename_edit.text(), self)
        if dialog.exec():
            self._set_filename_template(dialog.template())

    @Slot()
    def _browse_cookies_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose cookies file", "", "Cookies (*.txt);;All files (*)"
        )
        if path:
            self.cookies_file_edit.setText(path)

    @Slot(bool)
    def _on_embed_metadata_toggled(self, checked: bool) -> None:
        if checked and not self.embed_chapters_check.isChecked():
            self.embed_chapters_check.setChecked(True)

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
        new_mode = str(self.mode_combo.currentData() or "video")
        current_dir = self.dir_edit.text().strip()
        if current_dir and self._last_mode in self._dir_choices:
            self._dir_choices[self._last_mode] = current_dir
        self._last_mode = new_mode
        remembered = self._dir_choices.get(new_mode)
        if remembered:
            self.dir_edit.setText(remembered)
        self._rebuild_quality_options()
        self._rebuild_container_options()
        self._maybe_probe_url()

    @Slot()
    def _on_scope_changed(self) -> None:
        scope = str(self.scope_combo.currentData() or "single")
        self.playlist_items_edit.setEnabled(scope == "playlist")
        self.channel_group.setVisible(scope == "channel")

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
            "folder_template": self.folder_template_edit.text().strip(),
            "video_container": self._container_choices.get("video", "auto"),
            "audio_container": self._container_choices.get("audio", "m4a"),
            "audio_quality": str(self.audio_quality_combo.currentData() or "Best"),
            "keep_original": self.keep_original_check.isChecked(),
            "video_codec": str(self.video_codec_combo.currentData() or "auto"),
            "embed_metadata": self.embed_metadata_check.isChecked(),
            "embed_chapters": self.embed_chapters_check.isChecked(),
            "split_chapters": self.split_chapters_check.isChecked(),
            "metadata_title": self.metadata_title_edit.text().strip(),
            "metadata_artist": self.metadata_artist_edit.text().strip(),
            "metadata_album": self.metadata_album_edit.text().strip(),
            "embed_thumbnail": self.embed_thumbnail_check.isChecked(),
            "write_subs": self.write_subs_check.isChecked(),
            "embed_subs": self.embed_subs_check.isChecked(),
            "sub_langs": self.sub_langs_edit.text().strip() or "en",
            "sub_auto": self.sub_auto_check.isChecked(),
            "sponsorblock": self.sponsorblock_check.isChecked(),
            "sponsorblock_categories": self.sponsorblock_categories_edit.text().strip() or "sponsor",
            "sponsorblock_action": str(self.sponsorblock_action_combo.currentData() or "remove"),
            "cookies_from_browser": str(self.cookies_browser_combo.currentData() or ""),
            "cookies_profile": self.cookies_profile_edit.text().strip(),
            "cookies_file": self.cookies_file_edit.text().strip(),
            "proxy": self.proxy_edit.text().strip(),
            "rate_limit": self.rate_limit_edit.text().strip(),
            "scope": str(self.scope_combo.currentData() or "single"),
            "playlist_items": self.playlist_items_edit.text().strip(),
            "channel_max_videos": int(self.channel_limit_spin.value()),
            "channel_date_from": self.channel_date_from_edit.text().strip(),
            "channel_date_to": self.channel_date_to_edit.text().strip(),
            "download_archive": self.download_archive_check.isChecked(),
            "lazy_playlist": self.lazy_playlist_check.isChecked(),
        }

    def _preset_options(self) -> dict:
        opts = self._current_options()
        for key in ("output_dir", "playlist_items"):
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
            embed_chapters=bool(o.get("embed_chapters", True)),
            split_chapters=bool(o.get("split_chapters")),
            metadata_title=str(o.get("metadata_title") or ""),
            metadata_artist=str(o.get("metadata_artist") or ""),
            metadata_album=str(o.get("metadata_album") or ""),
            folder_template=str(o.get("folder_template") or ""),
            write_subs=bool(o.get("write_subs")),
            embed_subs=bool(o.get("embed_subs")),
            sub_langs=str(o.get("sub_langs") or "en"),
            sub_auto=bool(o.get("sub_auto", True)),
            embed_thumbnail=bool(o.get("embed_thumbnail")),
            sponsorblock=bool(o.get("sponsorblock")),
            sponsorblock_categories=str(o.get("sponsorblock_categories") or "sponsor"),
            sponsorblock_action=str(o.get("sponsorblock_action") or "remove"),
            cookies_from_browser=str(o.get("cookies_from_browser") or ""),
            cookies_profile=str(o.get("cookies_profile") or ""),
            cookies_file=str(o.get("cookies_file") or ""),
            proxy=str(o.get("proxy") or ""),
            rate_limit=str(o.get("rate_limit") or ""),
            # "playlist" is the legacy key from older queue.json files.
            scope=str(o.get("scope") or ("playlist" if o.get("playlist") else "single")),
            playlist_items=str(o.get("playlist_items") or "") or None,
            channel_max_videos=int(o.get("channel_max_videos") or 0),
            channel_date_from=str(o.get("channel_date_from") or ""),
            channel_date_to=str(o.get("channel_date_to") or ""),
            download_archive=bool(o.get("download_archive")),
            download_archive_path=(
                str(data_file("download-archive.txt")) if o.get("download_archive") else ""
            ),
            lazy_playlist=bool(o.get("lazy_playlist", True)),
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
        options = self._current_options()
        if self.ask_folder_check.isChecked():
            folder = QFileDialog.getExistingDirectory(
                self, "Choose download folder for this item", options["output_dir"] or str(Path.home())
            )
            if not folder:
                return
            options["output_dir"] = folder
        item = self._queue.add(url, options)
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

    @Slot()
    def _retry_selected(self) -> None:
        retried = 0
        for item_id in self._selected_queue_ids():
            if self._queue.retry(item_id):
                retried += 1
        if retried:
            self._queue.save()
            self._refresh_queue_table()

    @Slot()
    def _apply_options_to_selected(self) -> None:
        options = self._current_options()
        changed = 0
        for item_id in self._selected_queue_ids():
            if self._queue.update_options(item_id, options):
                changed += 1
        if changed:
            self._queue.save()
            self._refresh_queue_table()
            self._append_log(f"Applied current options to {changed} queue item(s).")

    def _move_selected(self, offset: int) -> None:
        ids = self._selected_queue_ids()
        if len(ids) != 1:
            return
        item_id = ids[0]
        if self._queue.move(item_id, offset):
            self._queue.save()
            self._refresh_queue_table()
            self._select_queue_item(item_id)

    def _select_queue_item(self, item_id: str) -> None:
        for row in range(self.queue_table.rowCount()):
            cell = self.queue_table.item(row, 0)
            if cell is not None and cell.data(Qt.UserRole) == item_id:
                self.queue_table.selectRow(row)
                return

    @staticmethod
    def _progress_text(item: QueueItem) -> str:
        text = f"{item.progress:.0f}%"
        if item.playlist_index and item.playlist_count:
            text += f" ({item.playlist_index}/{item.playlist_count})"
        return text

    @staticmethod
    def _status_color(item: QueueItem) -> QColor | None:
        colors = {
            STATUS_DONE: "#1a7f37",
            STATUS_ERROR: "#b00020",
            STATUS_CANCELLED: "#b35900",
        }
        color = colors.get(item.status)
        return QColor(color) if color else None

    def _make_status_cell(self, item: QueueItem) -> QTableWidgetItem:
        status_text = _STATUS_LABELS.get(item.status, item.status)
        status_cell = QTableWidgetItem(status_text)
        if item.error:
            status_cell.setToolTip(item.error)
        color = self._status_color(item)
        if color is not None:
            status_cell.setForeground(color)
        return status_cell

    def _refresh_queue_table(self) -> None:
        self.queue_group.setTitle(f"Queue ({len(self._queue.items)})")
        self.queue_table.setRowCount(len(self._queue.items))
        for row, item in enumerate(self._queue.items):
            title = item.title or item.url
            title_cell = QTableWidgetItem(title)
            title_cell.setData(Qt.UserRole, item.id)
            title_cell.setToolTip(item.url)
            self.queue_table.setItem(row, 0, title_cell)

            mode_cell = QTableWidgetItem(str(item.options.get("mode") or "video").capitalize())
            self.queue_table.setItem(row, 1, mode_cell)
            self.queue_table.setItem(row, 2, self._make_status_cell(item))
            self.queue_table.setItem(row, 3, QTableWidgetItem(self._progress_text(item)))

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
            self.queue_table.setItem(row, 2, self._make_status_cell(item))
            progress_cell = self.queue_table.item(row, 3)
            if progress_cell is not None:
                progress_cell.setText(self._progress_text(item))
            return

    def _update_queue_buttons(self) -> None:
        self.start_btn.setEnabled(not self._queue_running and self._queue.pending_count() > 0)
        self.stop_btn.setEnabled(self._queue_running)
        self._update_queue_action_buttons()

    def _update_queue_action_buttons(self) -> None:
        ids = self._selected_queue_ids() if hasattr(self, "queue_table") else []
        has_selection = bool(ids)
        self.retry_btn.setEnabled(has_selection)
        self.apply_opts_btn.setEnabled(has_selection)
        self.remove_btn.setEnabled(has_selection)
        self.move_up_btn.setEnabled(len(ids) == 1)
        self.move_down_btn.setEnabled(len(ids) == 1)

    def _parallel_limit(self) -> int:
        return int(self.parallel_spin.value())

    def _item_needs_ffmpeg(self, item: QueueItem) -> bool:
        o = item.options
        return ffmpeg_required_for_request(
            str(o.get("mode") or "video"),
            embed_metadata=bool(o.get("embed_metadata")),
            embed_thumbnail=bool(o.get("embed_thumbnail")),
            embed_subs=bool(o.get("embed_subs")),
            sponsorblock=bool(o.get("sponsorblock")),
            sponsorblock_action=str(o.get("sponsorblock_action") or "remove"),
            embed_chapters=bool(o.get("embed_chapters", True)),
            split_chapters=bool(o.get("split_chapters")),
        )

    @Slot()
    def _start_queue(self) -> None:
        if self._queue_running:
            return
        if self._queue.pending_count() == 0:
            QMessageBox.information(self, "Queue", "Add a URL to the queue first.")
            return

        ffmpeg_missing = not find_ffmpeg().ffmpeg_path and any(
            self._item_needs_ffmpeg(i) for i in self._queue.items if i.status == STATUS_PENDING
        )
        if ffmpeg_missing:
            res = QMessageBox.question(
                self,
                "ffmpeg required",
                "Some queued downloads need ffmpeg (audio, subtitles, thumbnail, metadata "
                "or SponsorBlock removal).\\n\\nOpen Settings to install it now?",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Yes,
            )
            if res == QMessageBox.Cancel:
                return
            if res == QMessageBox.Yes:
                self._open_settings()
                if not find_ffmpeg().ffmpeg_path:
                    return

        self._save_settings_from_ui()
        self.log_view.clear()
        self._queue_running = True
        self._update_queue_buttons()
        self._fill_worker_slots()

    @Slot()
    def _stop_queue(self) -> None:
        self._queue_running = False
        if self._workers:
            self._append_log("Cancelling active downloads...")
        for _, worker in self._workers.values():
            worker.cancel()
        self._update_queue_buttons()

    def _fill_worker_slots(self) -> None:
        if not self._queue_running:
            return

        while len(self._workers) < self._parallel_limit():
            item = self._queue.next_pending()
            if item is None:
                self._queue.save()
                self._refresh_queue_table()
                if not self._workers:
                    self._queue_running = False
                    self._update_queue_buttons()
                    self._on_queue_idle()
                return

            self._queue.save()
            self._refresh_queue_table()

            if self._item_needs_ffmpeg(item) and not find_ffmpeg().ffmpeg_path:
                self._queue.mark_error(item.id, "ffmpeg is required for this download")
                self._queue.save()
                self._refresh_queue_table()
                continue

            self._launch_item(item)

    def _launch_item(self, item: QueueItem) -> None:
        req = self._request_from_item(item)
        thread = QThread(self)
        worker = DownloadWorker(req, item.id)
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.started.connect(self._on_worker_started)
        worker.log.connect(self._append_log)
        worker.progress.connect(self._on_progress)
        worker.file_saved.connect(self._on_file_saved)
        worker.finished.connect(self._on_item_finished)
        worker.finished.connect(thread.quit)

        context = _DownloadContext(self, item.id, thread, worker)
        thread.finished.connect(context.on_thread_finished)
        self._worker_contexts[item.id] = context

        self._workers[item.id] = (thread, worker)
        self._add_active_row(item)
        self._append_log(f"Starting: {item.url}")
        if req.scope != "single":
            self._append_log(f"Scope: {req.scope} – downloading all matching items.")
        thread.start()

    @Slot(str)
    def _on_worker_started(self, url: str) -> None:
        self.status_label.setText(f"Downloading ({len(self._workers)} active)...")

    @Slot(dict)
    def _on_progress(self, payload: dict) -> None:
        item_id = str(payload.get("item_id") or "")
        if not item_id:
            return
        status = payload.get("status")
        percent = payload.get("percent")
        title = payload.get("title") or ""
        playlist_index = payload.get("playlist_index")
        n_entries = payload.get("n_entries")
        pi = int(playlist_index) if isinstance(playlist_index, (int, float)) else None
        nc = int(n_entries) if isinstance(n_entries, (int, float)) else None

        overall: float | None = None
        if isinstance(percent, (int, float)):
            overall = overall_progress(float(percent), pi, nc)
            self._queue.update_progress(item_id, overall, title, pi, nc)
            self._update_active_row(item_id, payload, overall)
        elif title:
            item = self._queue.find(item_id)
            if item is not None:
                item.title = title
        self._update_queue_row(item_id)
        self._update_overall_progress()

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
            active = f"[{len(self._workers)} active] " if len(self._workers) > 1 else ""
            self.status_label.setText(f"{active}Downloading{item_s} {pct_s} ({speed_s}, ETA {eta_s}){name}")
        elif status == "finished":
            self.status_label.setText("Download finished. Processing...")

    def _update_overall_progress(self) -> None:
        overall = queue_progress(self._queue.items)
        self.progress_bar.setValue(int(max(0, min(100, round(overall)))))
        active = len(self._workers)
        if active:
            self.setWindowTitle(f"yt-dlp GUI – {active} active ({overall:.0f}%)")
        else:
            self.setWindowTitle("yt-dlp GUI")

    # ------------------------------------------------------------ active panel
    def _add_active_row(self, item: QueueItem) -> None:
        if item.id in self._active_rows:
            return
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(2)

        title = QLabel(item.title or item.url)
        title.setStyleSheet("font-weight: 600;")
        title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        detail = QLabel("Starting...")
        detail.setStyleSheet("color: #555;")
        detail.setTextInteractionFlags(Qt.TextSelectableByMouse)

        top = QHBoxLayout()
        top.addWidget(title, 1)
        top.addWidget(detail)
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        vbox.addLayout(top)
        vbox.addWidget(bar)

        self.active_layout.addWidget(container)
        self._active_rows[item.id] = {
            "widget": container,
            "title": title,
            "detail": detail,
            "bar": bar,
        }
        self.active_group.setVisible(True)

    def _update_active_row(self, item_id: str, payload: dict, overall: float) -> None:
        row = self._active_rows.get(item_id)
        item = self._queue.find(item_id)
        if row is None or item is None:
            return
        row["title"].setText(item.title or item.url)
        row["bar"].setValue(int(max(0, min(100, round(overall)))))

        bits: list[str] = []
        percent = payload.get("percent")
        if isinstance(percent, (int, float)):
            bits.append(f"{percent:.1f}%")
        pi, nc = payload.get("playlist_index"), payload.get("n_entries")
        if pi and nc:
            bits.append(f"item {pi}/{nc}")
        speed = payload.get("speed")
        if isinstance(speed, (int, float)) and speed > 0:
            bits.append(f"{speed / 1024 / 1024:.2f} MB/s")
        eta = payload.get("eta")
        if isinstance(eta, (int, float)) and eta >= 0:
            bits.append(f"ETA {int(eta)}s")
        row["detail"].setText(" • ".join(bits) or "Processing...")

    def _remove_active_row(self, item_id: str) -> None:
        row = self._active_rows.pop(item_id, None)
        if row is not None:
            row["widget"].deleteLater()
        self.active_group.setVisible(bool(self._active_rows))

    @Slot(str, str)
    def _on_file_saved(self, item_id: str, path: str) -> None:
        if any(e.path == path for e in self._history.entries):
            return
        title = Path(path).stem
        url = ""
        mode = "video"
        item = self._queue.find(item_id)
        if item is not None:
            url = item.url
            mode = str(item.options.get("mode") or "video")
            title = item.title or title
        self._history.add(HistoryEntry(title=title, path=path, url=url, mode=mode))
        self._refresh_history_table()

    @Slot(dict)
    def _on_item_finished(self, result: dict) -> None:
        item_id = str(result.get("item_id") or "")
        if not item_id:
            return
        status = result.get("status")
        if status == "success":
            self._queue.mark_done(item_id)
        elif status == "cancelled":
            self._queue.mark_cancelled(item_id)
        else:
            self._queue.mark_error(item_id, str(result.get("error") or "Unknown error"))
        self._queue.save()
        self._refresh_queue_table()

        item = self._queue.find(item_id)
        label = (item.title or item.url) if item else item_id
        if status == "success":
            self._append_log(f"Completed: {label}")
        elif status == "cancelled":
            self._append_log(f"Cancelled: {label}")
        else:
            self._append_log(f"Error ({label}): {result.get('error') or 'Unknown error'}")

    def _on_worker_thread_finished(self, item_id: str, thread: QThread, worker: DownloadWorker) -> None:
        self._workers.pop(item_id, None)
        self._worker_contexts.pop(item_id, None)
        self._remove_active_row(item_id)
        worker.deleteLater()
        thread.deleteLater()
        self._refresh_ffmpeg_status()
        self._update_overall_progress()
        if self._queue_running:
            self._fill_worker_slots()
        else:
            self._update_queue_buttons()
            if not self._workers:
                self.status_label.setText("Stopped.")

    def _on_queue_idle(self) -> None:
        self._update_overall_progress()
        done = sum(1 for i in self._queue.items if i.status == STATUS_DONE)
        errors = sum(1 for i in self._queue.items if i.status == STATUS_ERROR)
        cancelled = sum(1 for i in self._queue.items if i.status == STATUS_CANCELLED)
        self.status_label.setText(f"Queue finished – {done} done, {errors} failed, {cancelled} cancelled.")
        if errors:
            QMessageBox.warning(
                self,
                "Queue finished",
                f"{errors} item(s) failed. See the queue status and log for details.",
            )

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

        if "filename_template" in options:
            self._set_filename_template(str(options["filename_template"]))
        elif "filename_preset" in options:
            idx = self.filename_preset_combo.findText(str(options["filename_preset"]))
            if idx >= 0:
                self.filename_preset_combo.setCurrentIndex(idx)

        if "folder_template" in options:
            self._set_folder_template(str(options["folder_template"]))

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

        for key, checkbox in (
            ("embed_metadata", self.embed_metadata_check),
            ("embed_chapters", self.embed_chapters_check),
            ("split_chapters", self.split_chapters_check),
            ("embed_thumbnail", self.embed_thumbnail_check),
            ("write_subs", self.write_subs_check),
            ("embed_subs", self.embed_subs_check),
            ("sub_auto", self.sub_auto_check),
            ("sponsorblock", self.sponsorblock_check),
        ):
            if key in options:
                checkbox.setChecked(bool(options[key]))

        for key, edit in (
            ("metadata_title", self.metadata_title_edit),
            ("metadata_artist", self.metadata_artist_edit),
            ("metadata_album", self.metadata_album_edit),
            ("sub_langs", self.sub_langs_edit),
            ("sponsorblock_categories", self.sponsorblock_categories_edit),
            ("cookies_profile", self.cookies_profile_edit),
            ("cookies_file", self.cookies_file_edit),
            ("proxy", self.proxy_edit),
            ("rate_limit", self.rate_limit_edit),
        ):
            if key in options:
                edit.setText(str(options[key]))

        if "sponsorblock_action" in options:
            idx = self.sponsorblock_action_combo.findData(str(options["sponsorblock_action"]))
            if idx >= 0:
                self.sponsorblock_action_combo.setCurrentIndex(idx)
        if "cookies_from_browser" in options:
            idx = self.cookies_browser_combo.findData(str(options["cookies_from_browser"]))
            if idx >= 0:
                self.cookies_browser_combo.setCurrentIndex(idx)

        if "scope" in options:
            idx = self.scope_combo.findData(str(options["scope"]))
            if idx >= 0:
                self.scope_combo.setCurrentIndex(idx)
        if "channel_max_videos" in options:
            self.channel_limit_spin.setValue(max(0, int(options["channel_max_videos"] or 0)))
        for key, edit in (
            ("channel_date_from", self.channel_date_from_edit),
            ("channel_date_to", self.channel_date_to_edit),
        ):
            if key in options:
                edit.setText(str(options[key]))
        if "download_archive" in options:
            self.download_archive_check.setChecked(bool(options["download_archive"]))
        if "lazy_playlist" in options:
            self.lazy_playlist_check.setChecked(bool(options["lazy_playlist"]))
        self._on_scope_changed()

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

    # ============================================================== drag & drop
    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        mime = event.mimeData()
        if mime.hasUrls() or mime.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # type: ignore[override]
        mime = event.mimeData()
        urls: list[str] = []
        if mime.hasUrls():
            urls = [u.toString() for u in mime.urls()]
        elif mime.hasText():
            urls = [line.strip() for line in mime.text().splitlines() if line.strip()]

        added = 0
        for url in urls:
            if url.startswith(("http://", "https://")):
                self._queue.add(url, self._current_options())
                added += 1
        if added:
            self._queue.save()
            self._refresh_queue_table()
            self._append_log(f"Added {added} URL(s) from drag & drop.")
            event.acceptProposedAction()

    # =================================================================== close
    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._queue_running = False
        for thread, worker in list(self._workers.values()):
            try:
                worker.cancel()
            except Exception:
                pass
            if thread.isRunning():
                thread.quit()
                thread.wait(1500)
        if self._probe_thread is not None and self._probe_thread.isRunning():
            self._probe_thread.quit()
            self._probe_thread.wait(10000)
        self._queue.save()
        self._save_settings_from_ui()
        super().closeEvent(event)
