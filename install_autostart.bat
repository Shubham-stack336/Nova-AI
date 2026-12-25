@echo off
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo Running first-time setup...
    python -m venv venv
    ".\venv\Scripts\python.exe" -m pip install --upgrade pip
    ".\venv\Scripts\pip.exe" install -r requirements.txt
)

set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS_TARGET=%~dp0start_nova_background.vbs"

(
echo Set shell = CreateObject("WScript.Shell"^)
echo shell.Run "wscript.exe """ ^& "%VBS_TARGET%" ^& """", 0, False
) > "%STARTUP_DIR%\NovaAI.vbs"

echo Nova AI Auto-Start installed!
echo Starting Nova in background now...
wscript.exe "%VBS_TARGET%"
echo Done! Ab aap kabhi bhi "Hello Nova" bol sakte hain (VS Code kholne ki zaroorat nahi).
pause
