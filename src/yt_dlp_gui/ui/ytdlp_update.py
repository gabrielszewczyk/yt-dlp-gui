from __future__ import annotations

import json
import ssl
import subprocess
import sys
import urllib.request
from pathlib import Path

import yt_dlp
from PySide6.QtCore import QObject, Signal, Slot

PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore

        cafile = certifi.where()
        if cafile and Path(cafile).is_file():
            return ssl.create_default_context(cafile=cafile)
    except Exception:
        pass
    return ssl.create_default_context()


class YtDlpWorker(QObject):
    """Checks PyPI or updates yt-dlp via pip in the current environment."""

    log = Signal(str)
    check_result = Signal(str, str)  # current, latest
    finished = Signal(object)  # error | None

    def __init__(self, action: str) -> None:
        super().__init__()
        self.action = action

    @Slot()
    def run(self) -> None:
        try:
            if self.action == "check":
                self._check()
            else:
                self._update()
            self.finished.emit(None)
        except Exception as e:
            self.finished.emit(e)

    def _check(self) -> None:
        current = yt_dlp.version.__version__
        req = urllib.request.Request(PYPI_URL, headers={"User-Agent": "yt-dlp-gui/0.1"})
        with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        latest = str((data.get("info") or {}).get("version") or "")
        self.check_result.emit(current, latest)

    def _update(self) -> None:
        if getattr(sys, "frozen", False):
            raise RuntimeError(
                "This is a packaged build. Download a newer release of the app instead of updating yt-dlp."
            )
        self.log.emit("Running: python -m pip install -U yt-dlp")
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"],
            capture_output=True,
            text=True,
        )
        for line in (proc.stdout or "").splitlines()[-15:]:
            self.log.emit(line)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or "pip failed").strip())
        self.log.emit("yt-dlp updated. Restart the app to use the new version.")
