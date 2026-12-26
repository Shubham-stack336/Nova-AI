@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   Nova AI - Local Companion Installer
echo ============================================

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ not found. Install Python from python.org and check "Add Python to PATH".
    pause
    exit /b 1
)

if not exist "companion_venv\Scripts\python.exe" (
    echo [1/2] Creating isolated companion environment...
    python -m venv companion_venv
)

echo [2/2] Installing companion dependencies (no API keys stored)...
".\companion_venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".\companion_venv\Scripts\pip.exe" install --quiet websockets pyautogui pillow pypdf python-dotenv

echo.
set /p PAIR_CODE="Enter 6-character pairing code from Nova Web UI (or press Enter to prompt later): "
if "%PAIR_CODE%"=="" (
    ".\companion_venv\Scripts\python.exe" companion_agent.py
) else (
    ".\companion_venv\Scripts\python.exe" companion_agent.py --pair "%PAIR_CODE%"
)
pause
