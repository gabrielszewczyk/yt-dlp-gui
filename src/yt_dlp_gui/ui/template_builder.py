from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)
from yt_dlp import YoutubeDL

# Example values used for the live preview.
SAMPLE_INFO: dict[str, Any] = {
    "title": "Example Video Title",
    "id": "dQw4w9WgXcQ",
    "uploader": "Example Channel",
    "channel": "Example Channel",
    "upload_date": "20240131",
    "timestamp": 1706659200,
    "duration": 213,
    "playlist_title": "Example Playlist",
    "playlist_index": 3,
    "resolution": "1920x1080",
    "height": 1080,
    "ext": "mp4",
    "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "extractor": "youtube",
}

_FILENAME_FIELDS = [
    ("Title", "title"),
    ("Video ID", "id"),
    ("Channel / uploader", "uploader"),
    ("Upload date", "upload_date"),
    ("Duration", "duration"),
    ("Playlist title", "playlist_title"),
    ("Playlist index", "playlist_index"),
    ("Height", "height"),
    ("Extension", "ext"),
]

_FOLDER_FIELDS = [
    ("Channel / uploader", "uploader"),
    ("Upload date", "upload_date"),
    ("Playlist title", "playlist_title"),
    ("Playlist index", "playlist_index"),
    ("Video ID", "id"),
    ("Extractor", "extractor"),
]

_ydl: YoutubeDL | None = None


def preview_template(template: str, info: dict[str, Any] | None = None) -> str:
    """Render a yt-dlp output template with sample data (or return an error)."""
    global _ydl
    if not (template or "").strip():
        return ""
    try:
        if _ydl is None:
            _ydl = YoutubeDL({"quiet": True, "no_warnings": True})
        return _ydl.evaluate_outtmpl(template, dict(info or SAMPLE_INFO))
    except Exception as e:  # invalid templates should never crash the UI
        return f"⚠ {e}"


class TemplateBuilderDialog(QDialog):
    """Small GUI for composing yt-dlp output templates with a live preview."""

    def __init__(
        self,
        template: str,
        parent=None,
        *,
        folder_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        self.folder_mode = folder_mode
        self.setWindowTitle("Folder template builder" if folder_mode else "Filename template builder")
        self.resize(620, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        intro = (
            "Build an optional subfolder template. Fields are filled in by yt-dlp for each download."
            if folder_mode
            else "Build the output filename template. Keep %(ext)s (or it will be appended automatically)."
        )
        note = QLabel(intro)
        note.setWordWrap(True)
        note.setStyleSheet("color: #555;")
        layout.addWidget(note)

        self.template_edit = QLineEdit(template)
        self.template_edit.setPlaceholderText(
            "%(uploader)s/%(upload_date>%Y)s" if folder_mode else "%(title).200s [%(id)s].%(ext)s"
        )
        self.template_edit.textChanged.connect(self._update_preview)
        layout.addWidget(self.template_edit)

        self.field_list = QListWidget()
        for label, field in _FOLDER_FIELDS if folder_mode else _FILENAME_FIELDS:
            item = QListWidgetItem(f"{label}  (%({field})s)")
            item.setData(Qt.UserRole, field)
            self.field_list.addItem(item)
        self.field_list.itemDoubleClicked.connect(lambda *_: self._insert_field())
        layout.addWidget(self.field_list, 1)

        insert_row = QHBoxLayout()
        self.insert_btn = QPushButton("Insert field")
        self.insert_btn.clicked.connect(self._insert_field)
        insert_row.addWidget(self.insert_btn)
        insert_row.addStretch(1)
        layout.addLayout(insert_row)

        self.preview_label = QLabel("")
        self.preview_label.setWordWrap(True)
        self.preview_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.preview_label.setStyleSheet("color: #1a5f37;")
        layout.addWidget(self.preview_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._update_preview()

    def _insert_field(self) -> None:
        item = self.field_list.currentItem()
        if item is None:
            return
        token = f"%({item.data(Qt.UserRole)})s"
        edit = self.template_edit
        text = edit.text()
        pos = edit.cursorPosition() if edit.hasFocus() else len(text)
        edit.setText(text[:pos] + token + text[pos:])
        edit.setCursorPosition(pos + len(token))
        edit.setFocus()

    def _update_preview(self) -> None:
        preview = preview_template(self.template_edit.text())
        self.preview_label.setText(f"Preview: {preview}" if preview else "Preview: (empty)")
        if preview.startswith("⚠"):
            self.preview_label.setStyleSheet("color: #b00020;")
        else:
            self.preview_label.setStyleSheet("color: #1a5f37;")

    def template(self) -> str:
        return self.template_edit.text().strip()
