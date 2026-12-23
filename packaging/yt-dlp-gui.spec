# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# SPECPATH is the directory containing this spec file (packaging/).
ROOT = Path(SPECPATH).parent
ICON = ROOT / "assets" / "icon.icns"

datas = collect_data_files("yt_dlp")
hiddenimports = collect_submodules("yt_dlp") + ["mutagen"]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="yt-dlp-gui",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="yt-dlp-gui",
)

app = BUNDLE(
    coll,
    name="yt-dlp-gui.app",
    icon=str(ICON) if ICON.exists() else None,
    bundle_identifier="local.yt-dlp-gui",
    info_plist={
        "CFBundleName": "yt-dlp GUI",
        "CFBundleDisplayName": "yt-dlp GUI",
        "CFBundleShortVersionString": "0.2.1",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
    },
)
