# Build the Windows executable with PyInstaller.
# Usage (from the repo root): powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

if (-not (Test-Path (Join-Path $Root "assets\icon.ico"))) {
    & $Python scripts\make_ico.py
}

& $Python -m PyInstaller --noconfirm --clean packaging/windows.spec

$Exe = Join-Path $Root "dist\yt-dlp-gui\yt-dlp-gui.exe"
if (Test-Path $Exe) {
    Write-Host "Built: $Exe"
} else {
    Write-Error "Build finished, but $Exe was not found."
    exit 1
}
