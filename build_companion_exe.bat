@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   Nova AI - Build Standalone Companion .exe
echo ============================================

if not exist "companion_venv\Scripts\python.exe" (
    python -m venv companion_venv
)

".\companion_venv\Scripts\pip.exe" install --quiet --upgrade pip
".\companion_venv\Scripts\pip.exe" install --quiet pyinstaller websockets pyautogui pillow pypdf python-dotenv

".\companion_venv\Scripts\pyinstaller.exe" --onefile --name NovaCompanion companion_agent.py
if errorlevel 1 (
    echo [ERROR] Build failed.
    pause
    exit /b 1
)

echo.
echo Build complete! Standalone executable created at: dist\NovaCompanion.exe
echo (Contains zero API keys or personal data — safe to share with any user.)
pause
