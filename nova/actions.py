from datetime import datetime
import os
from pathlib import Path
import subprocess
import urllib.parse
import webbrowser
import pyautogui
from nova.memory import add_note, add_reminder, list_notes, list_reminders
import re
import urllib.parse
import urllib.request


SAFE_WORKSPACE = Path("workspace")
SCREENSHOTS_DIR = Path("screenshots")

APP_ALLOWLIST = {
    "notepad": ("notepad.exe", "notepad.exe"),
    "calculator": ("calc.exe", "CalculatorApp.exe"),
    "paint": ("mspaint.exe", "mspaint.exe"),
    "cmd": ("cmd.exe", "cmd.exe"),
    "explorer": ("explorer.exe", "explorer.exe"),
    "chrome": ("chrome.exe", "chrome.exe"),
    "edge": ("msedge.exe", "msedge.exe"),
    "vscode": ("code", "Code.exe"),
}

WEBSITE_ALLOWLIST = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
}

RISKY_ACTIONS = {"delete_file", "shutdown_pc"}


def _safe_name(name: str) -> str:
    return Path(name.strip()).name


def open_app(app: str = "") -> str:
    key = app.lower().strip()
    if key not in APP_ALLOWLIST:
        supported = ", ".join(APP_ALLOWLIST.keys())
        return f"Main abhi sirf yeh apps khol sakti hoon: {supported}."
    launch_cmd, _ = APP_ALLOWLIST[key]
    try:
        subprocess.Popen(launch_cmd, shell=True)
        return f"{key} khol diya hai."
    except Exception as e:
        return f"{key} kholne mein error aaya: {e}"


def close_app(app: str = "") -> str:
    key = app.lower().strip()
    if key not in APP_ALLOWLIST:
        return f"Main {app} ko close nahi kar sakti kyunki woh allowed list mein nahi hai."
    _, exe_name = APP_ALLOWLIST[key]
    result = subprocess.run(
        ["taskkill", "/IM", exe_name, "/F"],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return f"{key} band kar diya hai."
    return f"{key} shayad pehle se band hai."


def open_website(site: str = "") -> str:
    key = site.lower().strip()
    url = WEBSITE_ALLOWLIST.get(key)
    if not url:
        if key.startswith(("http://", "https://")):
            url = key
        elif "." in key and " " not in key:
            url = f"https://{key}"
        else:
            return f"Mujhe {site} ka valid website address nahi mila."
    webbrowser.open(url)
    return f"{site} browser mein khol diya hai."


def search_google(query: str = "") -> str:
    if not query.strip():
        return "Google par kya search karna hai? Please dubara batayein."
    encoded = urllib.parse.quote_plus(query.strip())
    webbrowser.open(f"https://www.google.com/search?q={encoded}")
    return f"Google par {query} search kar diya hai."


def search_youtube(query: str = "") -> str:
    if not query.strip():
        return "YouTube par kya search karna hai? Please dubara batayein."
    encoded = urllib.parse.quote_plus(query.strip())
    webbrowser.open(f"https://www.youtube.com/results?search_query={encoded}")    
    return f"YouTube par {query} search kar diya hai."

def play_youtube(query: str = "") -> str:
    if not query.strip():
        return "YouTube par kya play karna hai?"
    encoded = urllib.parse.quote_plus(query.strip())
    search_url = f"https://www.youtube.com/results?search_query={encoded}"
    try:
        req = urllib.request.Request(search_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        match = re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
        if match:
            webbrowser.open(f"https://www.youtube.com/watch?v={match.group(1)}")
            return f"YouTube par {query} play kar diya hai."
    except Exception:
        pass
    webbrowser.open(search_url)
    return f"YouTube par {query} search kar diya hai."


def control_volume(action: str = "up") -> str:
    mode = action.lower().strip()
    if mode in ("up", "increase", "badhao"):
        for _ in range(5):
            pyautogui.press("volumeup")
        return "Volume badha diya hai."
    if mode in ("down", "decrease", "kam"):
        for _ in range(5):
            pyautogui.press("volumedown")
        return "Volume kam kar diya hai."
    if mode in ("mute", "unmute", "chup"):
        pyautogui.press("volumemute")
        return "Volume mute ya unmute toggle kar diya hai."
    return "Volume ke liye up, down, ya mute bolein."


def take_screenshot() -> str:
    SCREENSHOTS_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = SCREENSHOTS_DIR / f"screenshot_{timestamp}.png"
    image = pyautogui.screenshot()
    image.save(file_path)
    return f"Screenshot save kar diya hai: {file_path}"


def create_folder(name: str = "") -> str:
    clean = _safe_name(name)
    if not clean:
        return "Folder ka kya naam rakhna hai?"
    SAFE_WORKSPACE.mkdir(exist_ok=True)
    target = SAFE_WORKSPACE / clean
    target.mkdir(exist_ok=True)
    return f"Workspace mein {clean} folder bana diya hai."


def create_file(name: str = "", content: str = "") -> str:
    clean = _safe_name(name)
    if not clean:
        return "File ka kya naam rakhna hai?"
    SAFE_WORKSPACE.mkdir(exist_ok=True)
    target = SAFE_WORKSPACE / clean
    target.write_text(content, encoding="utf-8")
    return f"Workspace mein {clean} file bana di hai."

def write_code(filename: str = "snippet.py", code: str = "") -> str:
    clean = _safe_name(filename) or "snippet.py"
    if not code.strip():
        return "Kis language ya topic ka code likhna hai?"
    SAFE_WORKSPACE.mkdir(exist_ok=True)
    target = SAFE_WORKSPACE / clean
    target.write_text(code, encoding="utf-8")
    return f"Code workspace/{clean} mein save kar diya hai."

def delete_file(name: str = "") -> str:
    clean = _safe_name(name)
    if not clean:
        return "Kaunsi file delete karni hai?"
    target = SAFE_WORKSPACE / clean
    if not target.exists():
        return f"Workspace mein {clean} file nahi mili."
    if target.is_file():
        target.unlink()
        return f"{clean} file delete kar di hai."
    return "Safety ke liye main sirf files delete kar sakti hoon, folders nahi."


def shutdown_pc() -> str:
    os.system("shutdown /s /t 10")
    return "PC 10 seconds mein shutdown ho jayega."


def get_time_date() -> str:
    now = datetime.now()
    return now.strftime("Abhi time %I:%M %p hai, aur aaj ki date %d %B %Y hai.")


def save_note(content: str = "") -> str:
    if not content.strip():
        return "Note mein kya save karna hai?"
    add_note(content.strip())
    return f"Note save kar diya hai: {content.strip()}"


def get_notes() -> str:
    notes = list_notes()
    if not notes:
        return "Abhi koi notes saved nahi hain."
    joined = ". ".join(f"{i + 1}: {n}" for i, n in enumerate(notes))
    return f"Aapke recent notes hain: {joined}"


def save_reminder(text: str = "", time: str = "") -> str:
    if not text.strip():
        return "Kis cheez ka reminder lagana hai?"
    add_reminder(text.strip(), time.strip())
    if time.strip():
        return f"Reminder save kar diya hai: {text.strip()}, {time.strip()} ke liye."
    return f"Reminder save kar diya hai: {text.strip()}"


def get_reminders() -> str:
    reminders = list_reminders()
    if not reminders:
        return "Abhi koi reminders saved nahi hain."
    items = []
    for i, (text, r_time) in enumerate(reminders, start=1):
        items.append(f"{i}: {text}" + (f" ({r_time})" if r_time else ""))
    return "Aapke reminders hain: " + ". ".join(items)


ALLOWED_ACTIONS = {
    "open_app": open_app,
    "close_app": close_app,
    "open_website": open_website,
    "search_google": search_google,
    "search_youtube": search_youtube,
    "control_volume": control_volume,
    "take_screenshot": take_screenshot,
    "create_folder": create_folder,
    "create_file": create_file,
    "delete_file": delete_file,
    "shutdown_pc": shutdown_pc,
    "get_time_date": get_time_date,
    "save_note": save_note,
    "get_notes": get_notes,
    "save_reminder": save_reminder,
    "get_reminders": get_reminders,
    "write_code": write_code,
    "play_youtube": play_youtube,
}


def execute_action(action_name: str, params: dict) -> str:
    func = ALLOWED_ACTIONS.get(action_name)
    if not func:
        return (
            "I can't do this yet. Is feature ko add karne ke liye nova/actions.py mein "
            "ek naya Python function banakar ALLOWED_ACTIONS dictionary mein register karein."
        )
    try:
        return func(**params)
    except TypeError:
        return "Mujhe is command ke parameters samajh nahi aaye. Please dubara clear bolein."
    except Exception as e:
        return f"Action chalane mein error aaya: {e}"