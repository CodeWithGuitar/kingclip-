@echo off
REM KingClip - one click launcher
REM ASCII only on purpose: non-ASCII content in .bat breaks on some Windows setups.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Run scripts\setup.ps1 first.
    pause
    exit /b 1
)

echo Starting KingClip...
echo Close this window to stop the service.
echo.
".venv\Scripts\python.exe" -m kingclip web --port 8000
pause
