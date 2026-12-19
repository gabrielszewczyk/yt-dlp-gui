from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from ..core.binaries import ensure_managed_ffmpeg


class FfmpegInstallWorker(QObject):
    """Downloads/installs a managed ffmpeg copy into the app support directory."""

    log = Signal(str)
    progress = Signal(int, int)  # bytes read, total (-1 if unknown)
    finished = Signal(object, object)  # BinaryStatus | None, error | None

    @Slot()
    def run(self) -> None:
        try:
            status = ensure_managed_ffmpeg(
                log_cb=self.log.emit,
                progress_cb=lambda read, total: self.progress.emit(read, total if total else -1),
            )
            self.finished.emit(status, None)
        except Exception as e:
            self.finished.emit(None, e)
