from __future__ import annotations

from typing import Any

import yt_dlp
from PySide6.QtCore import QObject, Signal, Slot
from yt_dlp.postprocessor import PostProcessor

from .options import DownloadRequest, build_ydl_options, ssl_cert_env


class DownloadCancelled(Exception):
    pass


class MetadataOverridePP(PostProcessor):
    """Overrides metadata fields before the file is written (runs pre-process)."""

    def __init__(
        self,
        downloader,
        *,
        title: str = "",
        artist: str = "",
        album: str = "",
    ) -> None:
        super().__init__(downloader)
        self._title = (title or "").strip()
        self._artist = (artist or "").strip()
        self._album = (album or "").strip()

    def run(self, information):
        if self._title:
            information["title"] = self._title
        if self._artist:
            information["artist"] = self._artist
        if self._album:
            information["album"] = self._album
        return [], information


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except Exception:
        return None


class DownloadWorker(QObject):
    progress = Signal(dict)  # normalized progress payload
    log = Signal(str)
    finished = Signal(dict)  # {status: "success"/"cancelled"/"error", ...}
    started = Signal(str)
    file_saved = Signal(str, str)  # item id, final path of each saved file

    def __init__(self, request: DownloadRequest, item_id: str = "") -> None:
        super().__init__()
        self.request = request
        self.item_id = item_id
        self._cancelled = False

    @Slot()
    def cancel(self) -> None:
        self._cancelled = True

    def _emit_log(self, message: str) -> None:
        self.log.emit(message)

    def _file_hook(self, filename: str) -> None:
        self.file_saved.emit(self.item_id, str(filename))

    def _progress_hook(self, d: dict[str, Any]) -> None:
        if self._cancelled:
            raise DownloadCancelled("Download cancelled by user")

        status = d.get("status")
        info = d.get("info_dict") or {}
        title = info.get("title") or d.get("filename") or ""
        total = _safe_float(d.get("total_bytes")) or _safe_float(d.get("total_bytes_estimate"))
        downloaded = _safe_float(d.get("downloaded_bytes"))
        percent = None
        if total and downloaded is not None and total > 0:
            percent = max(0.0, min(100.0, (downloaded / total) * 100.0))

        payload = {
            "item_id": self.item_id,
            "status": status,
            "title": title,
            "filename": d.get("filename"),
            "percent": percent,
            "downloaded_bytes": downloaded,
            "total_bytes": total,
            "speed": _safe_float(d.get("speed")),
            "eta": _safe_float(d.get("eta")),
            "playlist_index": info.get("playlist_index"),
            "n_entries": info.get("n_entries") or info.get("playlist_count"),
        }

        # Human-friendly status line
        if status == "downloading":
            pct = f"{percent:5.1f}%" if percent is not None else "  ?  %"
            speed = payload["speed"]
            eta = payload["eta"]
            speed_s = f"{speed / 1024 / 1024:,.2f} MB/s" if speed else "-"
            eta_s = f"{int(eta)}s" if eta else "-"
            item_s = ""
            if payload["playlist_index"] and payload["n_entries"]:
                item_s = f" [item {payload['playlist_index']}/{payload['n_entries']}]"
            self.log.emit(f"Downloading{item_s} {pct} at {speed_s}, ETA {eta_s}")
        elif status == "finished":
            self.log.emit("Download finished. Processing...")

        self.progress.emit(payload)

    @Slot()
    def run(self) -> None:
        req = self.request
        url = (req.url or "").strip()
        if not url:
            self.finished.emit({"item_id": self.item_id, "status": "error", "error": "URL is empty."})
            return

        try:
            opts = build_ydl_options(
                req,
                progress_hook=self._progress_hook,
                log_hook=self._emit_log,
                file_hook=self._file_hook,
            )

            self.started.emit(url)
            self.log.emit(f"Starting: {url}")
            with ssl_cert_env(opts):
                with yt_dlp.YoutubeDL(opts) as ydl:
                    if any(
                        (value or "").strip()
                        for value in (req.metadata_title, req.metadata_artist, req.metadata_album)
                    ):
                        ydl.add_post_processor(
                            MetadataOverridePP(
                                ydl,
                                title=req.metadata_title,
                                artist=req.metadata_artist,
                                album=req.metadata_album,
                            ),
                            when="pre_process",
                        )
                    ydl.download([url])
            if self._cancelled:
                # Should normally be raised from hook, but guard anyway.
                self.finished.emit(
                    {"item_id": self.item_id, "status": "cancelled", "error": "Download cancelled by user."}
                )
                return
            self.finished.emit({"item_id": self.item_id, "status": "success"})
        except DownloadCancelled as e:
            self.log.emit(str(e))
            self.finished.emit({"item_id": self.item_id, "status": "cancelled", "error": str(e)})
        except yt_dlp.utils.DownloadError as e:
            msg = str(e).strip()
            # Clean common prefix noise
            msg = msg.replace("ERROR: ", "", 1)
            self.log.emit(f"Error: {msg}")
            self.finished.emit({"item_id": self.item_id, "status": "error", "error": msg})
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            self.log.emit(f"Error: {msg}")
            self.finished.emit({"item_id": self.item_id, "status": "error", "error": msg})
