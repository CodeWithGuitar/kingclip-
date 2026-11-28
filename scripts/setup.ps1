# KingClip local bootstrap (Windows PowerShell)
# ASCII-only on purpose: non-ASCII script content breaks on some Windows setups.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "[1/5] Checking FFmpeg..." -ForegroundColor Cyan
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "  FFmpeg not found in PATH. Install it first: https://www.gyan.dev/ffmpeg/builds/" -ForegroundColor Red
    exit 1
}
ffmpeg -version | Select-Object -First 1

Write-Host "[2/5] Creating venv at .venv ..." -ForegroundColor Cyan
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    python -m venv .venv
}
$py = Join-Path $root ".venv\Scripts\python.exe"

Write-Host "[3/5] Configuring PyPI mirror ..." -ForegroundColor Cyan
& $py -m pip config --site set global.index-url https://mirrors.aliyun.com/pypi/simple/ | Out-Null
& $py -m pip config --site set global.trusted-host mirrors.aliyun.com | Out-Null
& $py -m pip config --site set global.timeout 60 | Out-Null

Write-Host "[4/5] Installing dependencies (in order, may take 10-20 min) ..." -ForegroundColor Cyan
$pkgs = @(
    "setuptools>=68", "wheel",
    "onnxruntime>=1.18",
    "opencv-python-headless",
    "rapidocr>=3.10",
    "pydantic>=2.9", "pydantic-settings>=2.5",
    "pytest>=8", "ruff>=0.7"
)
foreach ($pkg in $pkgs) {
    Write-Host "  -> $pkg"
    & $py -m pip install --no-cache-dir $pkg
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  FAILED: $pkg (retry this one manually, do not reinstall everything)" -ForegroundColor Red
        exit 1
    }
}
& $py -m pip install -e . --no-deps

Write-Host "[5/5] Running tests ..." -ForegroundColor Cyan
& $py -m pytest -m "not slow" -q

Write-Host ""
Write-Host "Done. Activate with: .venv\Scripts\activate" -ForegroundColor Green
Write-Host "Try: python -m kingclip --version" -ForegroundColor Green
