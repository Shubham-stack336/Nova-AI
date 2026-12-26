@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   Nova AI - New Laptop Setup Wizard
echo ============================================

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ nahi mila. Please install Python from python.org and check "Add Python to PATH".
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Virtual environment create nahi ho paya.
        pause
        exit /b 1
    )
)

echo [2/4] Installing required Python packages...
".\venv\Scripts\python.exe" -m pip install --upgrade pip
".\venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo [WARN] Kuch optional voice packages fail hue, core packages install kar rahe hain...
    ".\venv\Scripts\pip.exe" install fastapi uvicorn websockets groq python-dotenv pyautogui pillow edge-tts pygame pyttsx3 SpeechRecognition google-api-python-client google-auth-httplib2 google-auth-oauthlib psycopg2-binary
)

if not exist ".env" (
    echo [3/4] Setting up .env (API keys)...
    set /p GROQ_KEY="Apna GROQ_API_KEY enter karein (console.groq.com se free milta hai): "
    (
        echo GROQ_API_KEY=%GROQ_KEY%
        echo DATABASE_URL=
    ) > ".env"
) else (
    echo [3/4] .env file already exists. Skipping key prompt.
)

if not exist "contacts.json" (
    if exist "contacts.example.json" (
        copy "contacts.example.json" "contacts.json" >nul
        echo [4/4] contacts.json created! Apne real contacts add karne ke liye contacts.json edit karein.
    )
) else (
    echo [4/4] contacts.json already exists.
)

echo.
echo Setup complete! Ab start_nova.bat (ya install_autostart.bat) run karein.
pause
