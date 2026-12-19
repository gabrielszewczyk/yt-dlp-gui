from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .ui.main_window import MainWindow


def _configure_ssl_certs() -> None:
    """Best-effort fix for macOS Python SSL CA verification issues."""
    # Respect user-provided configuration.
    for key in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        val = os.environ.get(key)
        if val and Path(val).is_file():
            return

    cafile = None
    try:
        import certifi  # type: ignore

        candidate = certifi.where()
        if candidate and Path(candidate).is_file():
            cafile = candidate
    except Exception:
        cafile = None

    if not cafile:
        for candidate in (
            "/etc/ssl/cert.pem",
            "/private/etc/ssl/cert.pem",
            "/opt/homebrew/etc/openssl@3/cert.pem",
            "/usr/local/etc/openssl@3/cert.pem",
            "/etc/ssl/certs/ca-certificates.crt",
        ):
            if Path(candidate).is_file():
                cafile = candidate
                break

    if cafile:
        os.environ.setdefault("SSL_CERT_FILE", cafile)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", cafile)
        os.environ.setdefault("CURL_CA_BUNDLE", cafile)


def main() -> int:
    _configure_ssl_certs()
    app = QApplication(sys.argv)
    app.setApplicationName("yt-dlp-gui")
    app.setOrganizationName("yt-dlp-gui")
    app.setOrganizationDomain("local.yt-dlp-gui")

    window = MainWindow()
    window.show()
    return app.exec()
