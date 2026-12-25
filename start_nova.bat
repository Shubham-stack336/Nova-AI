@echo off
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo Creating virtual environment for first-time setup...
    python -m venv venv
    if errorlevel 1 (
        echo Failed to create venv. Please install Python 3.10+ and try again.
        pause
        exit /b 1
    )
    echo Installing dependencies...
    ".\venv\Scripts\python.exe" -m pip install --upgrade pip
    ".\venv\Scripts\pip.exe" install -r requirements.txt
)

if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo Created .env from .env.example. Please add your GROQ_API_KEY in .env and restart.
        notepad ".env"
        pause
        exit /b 0
    )
)

powershell -NoProfile -Command "$pids = (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).OwningProcess | Select-Object -Unique; if ($pids) { Stop-Process -Id $pids -Force }" >nul 2>&1

echo Starting Nova (Backend + React UI + Voice)...
".\venv\Scripts\python.exe" server.py
pause
