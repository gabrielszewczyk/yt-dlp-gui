from __future__ import annotations

import os
import platform
import shutil
import ssl
import stat
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


APP_DIR_NAME = "yt-dlp-gui"


@dataclass
class BinaryStatus:
    ffmpeg_path: str | None
    ffprobe_path: str | None
    source: str  # "managed" | "system" | "missing"
    managed_dir: str


def app_support_dir() -> Path:
    # macOS-first path; still sensible on other Unix-like systems as fallback.
    home = Path.home()
    if platform.system() == "Darwin":
        return home / "Library" / "Application Support" / APP_DIR_NAME
    return home / f".{APP_DIR_NAME}"


def managed_bin_dir() -> Path:
    d = app_support_dir() / "bin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _is_executable_file(p: Path) -> bool:
    return p.is_file() and os.access(str(p), os.X_OK)


def _which(name: str) -> str | None:
    return shutil.which(name)


def find_ffmpeg() -> BinaryStatus:
    bin_dir = managed_bin_dir()
    managed_ffmpeg = bin_dir / "ffmpeg"
    managed_ffprobe = bin_dir / "ffprobe"
    if _is_executable_file(managed_ffmpeg):
        ffprobe = str(managed_ffprobe) if _is_executable_file(managed_ffprobe) else _which("ffprobe")
        return BinaryStatus(str(managed_ffmpeg), ffprobe, "managed", str(bin_dir))

    sys_ffmpeg = _which("ffmpeg")
    sys_ffprobe = _which("ffprobe")
    if sys_ffmpeg:
        return BinaryStatus(sys_ffmpeg, sys_ffprobe, "system", str(bin_dir))

    return BinaryStatus(None, sys_ffprobe, "missing", str(bin_dir))


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=False)


def verify_ffmpeg(ffmpeg_path: str) -> tuple[bool, str]:
    try:
        p = subprocess.run([ffmpeg_path, "-version"], text=True, capture_output=True, check=False, timeout=10)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    if p.returncode != 0:
        msg = (p.stderr or p.stdout or "").strip()
        return False, msg or f"ffmpeg exited with code {p.returncode}"
    first = (p.stdout or "").splitlines()[:1]
    return True, (first[0] if first else "ffmpeg is available")


def _clear_quarantine(path: Path) -> None:
    # Best-effort only (macOS). Ignore failures.
    if platform.system() != "Darwin":
        return
    if not path.exists():
        return
    try:
        subprocess.run(
            ["xattr", "-dr", "com.apple.quarantine", str(path)],
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
        )
    except Exception:
        pass


def _chmod_x(path: Path) -> None:
    if not path.exists() or not path.is_file():
        return
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _ssl_context_for_downloads() -> ssl.SSLContext:
    # Prefer certifi bundle (fixes macOS python.org builds missing CA config).
    try:
        import certifi  # type: ignore

        cafile = certifi.where()
        if cafile and Path(cafile).is_file():
            return ssl.create_default_context(cafile=cafile)
    except Exception:
        pass

    # Fall back to common system CA locations.
    for candidate in (
        "/etc/ssl/cert.pem",
        "/private/etc/ssl/cert.pem",
        "/opt/homebrew/etc/openssl@3/cert.pem",
        "/usr/local/etc/openssl@3/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
    ):
        p = Path(candidate)
        if p.is_file():
            try:
                return ssl.create_default_context(cafile=str(p))
            except Exception:
                pass

    return ssl.create_default_context()


def _download_file(url: str, dest: Path, progress_cb: Callable[[int, int | None], None] | None = None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "yt-dlp-gui/0.1"})
    context = _ssl_context_for_downloads()
    with urllib.request.urlopen(req, timeout=60, context=context) as resp:  # noqa: S310 (user-approved managed download source)
        total = resp.headers.get("Content-Length")
        total_i = int(total) if total and total.isdigit() else None
        read = 0
        chunk = 1024 * 256
        with open(dest, "wb") as f:
            while True:
                data = resp.read(chunk)
                if not data:
                    break
                f.write(data)
                read += len(data)
                if progress_cb:
                    progress_cb(read, total_i)


def _extract_archive(archive: Path, dest_dir: Path) -> None:
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest_dir)
        return
    if name.endswith((".tar.xz", ".tar.gz", ".tgz", ".tar")):
        mode = "r:*"
        with tarfile.open(archive, mode) as tf:
            tf.extractall(dest_dir)  # noqa: S202 trusted source in this context; paths are from archive
        return
    raise RuntimeError(f"Unsupported archive format: {archive.name}")


def _find_binary_in_tree(root: Path, name: str) -> Path | None:
    # Look for exact filename matches (common layouts: bin/ffmpeg, ffmpeg)
    candidates: list[Path] = []
    for p in root.rglob(name):
        if p.is_file():
            candidates.append(p)
    if not candidates:
        return None
    # Prefer shortest path (usually bin/ffmpeg)
    candidates.sort(key=lambda p: (len(str(p)), str(p)))
    return candidates[0]


def _macos_ffmpeg_download_urls() -> list[str]:
    # Reputable community builds of static ffmpeg for macOS.
    # We try a couple of common archive variants for robustness.
    arch = platform.machine().lower()
    if arch in {"arm64", "aarch64"}:
        return [
            "https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release/ffmpeg.zip",
            "https://ffmpeg.martin-riedl.de/redirect/latest/macos/arm64/release/ffmpeg.tar.xz",
        ]
    # Intel
    return [
        "https://ffmpeg.martin-riedl.de/redirect/latest/macos/amd64/release/ffmpeg.zip",
        "https://ffmpeg.martin-riedl.de/redirect/latest/macos/amd64/release/ffmpeg.tar.xz",
    ]


def ensure_managed_ffmpeg(
    *,
    log_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int | None], None] | None = None,
) -> BinaryStatus:
    """
    Download and install ffmpeg/ffprobe into the app support bin dir (macOS-first).
    Raises RuntimeError on failure.
    """
    if platform.system() != "Darwin":
        raise RuntimeError("Automatic ffmpeg download is currently implemented for macOS only. Install ffmpeg and ensure it's on PATH.")

    bin_dir = managed_bin_dir()
    target_ffmpeg = bin_dir / "ffmpeg"
    target_ffprobe = bin_dir / "ffprobe"

    urls = _macos_ffmpeg_download_urls()
    last_err: Exception | None = None

    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    with tempfile.TemporaryDirectory(prefix="yt-dlp-gui-ffmpeg-") as td:
        tmp = Path(td)
        for url in urls:
            try:
                name = url.rsplit("/", 1)[-1]
                archive = tmp / name
                log(f"Downloading ffmpeg from {url} ...")
                _download_file(url, archive, progress_cb=progress_cb)
                extract_dir = tmp / "extract"
                extract_dir.mkdir(parents=True, exist_ok=True)
                log("Extracting ffmpeg archive...")
                _extract_archive(archive, extract_dir)

                ffmpeg_src = _find_binary_in_tree(extract_dir, "ffmpeg")
                ffprobe_src = _find_binary_in_tree(extract_dir, "ffprobe")
                if not ffmpeg_src:
                    raise RuntimeError("Downloaded archive did not contain an ffmpeg binary.")

                shutil.copy2(ffmpeg_src, target_ffmpeg)
                _chmod_x(target_ffmpeg)
                _clear_quarantine(target_ffmpeg)

                if ffprobe_src:
                    shutil.copy2(ffprobe_src, target_ffprobe)
                    _chmod_x(target_ffprobe)
                    _clear_quarantine(target_ffprobe)
                elif target_ffprobe.exists():
                    # Leave existing ffprobe if present
                    pass

                ok, msg = verify_ffmpeg(str(target_ffmpeg))
                if not ok:
                    raise RuntimeError(f"ffmpeg verification failed: {msg}")

                log(msg)
                return find_ffmpeg()
            except Exception as e:  # try next URL
                last_err = e
                log(f"ffmpeg install attempt failed: {e}")
                continue

    raise RuntimeError(f"Could not install ffmpeg automatically. Last error: {last_err}")


def ffmpeg_required_for_request(mode: str) -> bool:
    # Audio extraction requires ffmpeg. Some video merges also benefit/require it,
    # but we only hard-require for audio in v1 to keep simple downloads working.
    return mode == "audio"
