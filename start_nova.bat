@echo off
cd /d "%~dp0"
echo Starting Nova (Backend + React UI + Voice)...
".\venv\Scripts\python.exe" server.py
pause