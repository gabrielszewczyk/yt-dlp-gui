from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

import yt_dlp

from .options import DownloadRequest, build_ydl_options


class DownloadCancelled(Exception):
    pass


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

    def __init__(self, request: DownloadRequest) -> None:
        super().__init__()
        self.request = request
        self._cancelled = False

    @Slot()
    def cancel(self) -> None:
        self._cancelled = True

    def _emit_log(self, message: str) -> None:
        self.log.emit(message)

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
            "status": status,
            "title": title,
            "filename": d.get("filename"),
            "percent": percent,
            "downloaded_bytes": downloaded,
            "total_bytes": total,
            "speed": _safe_float(d.get("speed")),
            "eta": _safe_float(d.get("eta")),
        }

        # Human-friendly status line
        if status == "downloading":
            pct = f"{percent:5.1f}%" if percent is not None else "  ?  %"
            speed = payload["speed"]
            eta = payload["eta"]
            speed_s = f"{speed / 1024 / 1024:,.2f} MB/s" if speed else "-"
            eta_s = f"{int(eta)}s" if eta else "-"
            self.log.emit(f"Downloading {pct} at {speed_s}, ETA {eta_s}")
        elif status == "finished":
            self.log.emit("Download finished. Processing...")

        self.progress.emit(payload)

    @Slot()
    def run(self) -> None:
        req = self.request
        url = (req.url or "").strip()
        if not url:
            self.finished.emit({"status": "error", "error": "URL is empty."})
            return

        old_env = {}
        try:
            opts = build_ydl_options(req, progress_hook=self._progress_hook, log_hook=self._emit_log)

            # Ensure SSL CA bundle is visible to Python/requests stacks used by yt-dlp on macOS.
            cafile = opts.pop("_ca_bundle", None) or opts.get("cacerts")
            if cafile and isinstance(cafile, str):
                for k in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
                    old_env[k] = os.environ.get(k)
                    os.environ[k] = cafile

            self.started.emit(url)
            self.log.emit(f"Starting: {url}")
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            if self._cancelled:
                # Should normally be raised from hook, but guard anyway.
                self.finished.emit({"status": "cancelled", "error": "Download cancelled by user."})
                return
            self.finished.emit({"status": "success"})
        except DownloadCancelled as e:
            self.log.emit(str(e))
            self.finished.emit({"status": "cancelled", "error": str(e)})
        except yt_dlp.utils.DownloadError as e:
            msg = str(e).strip()
            # Clean common prefix noise
            msg = msg.replace("ERROR: ", "", 1)
            self.log.emit(f"Error: {msg}")
            self.finished.emit({"status": "error", "error": msg})
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            self.log.emit(f"Error: {msg}")
            self.finished.emit({"status": "error", "error": msg})
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
