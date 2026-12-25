import base64
import ctypes
from datetime import datetime
import email
from email.header import decode_header
from email.message import EmailMessage
import imaplib
from io import BytesIO
import os
from pathlib import Path
import shutil
import smtplib
import subprocess
import time
import urllib.parse
import webbrowser
from groq import Groq
from nova.memory import add_note, add_reminder, get_all_facts, list_notes, list_reminders, save_fact as db_save_fact
import re
import urllib.request


def _get_pyautogui():
    try:
        import pyautogui
        return pyautogui
    except Exception:
        return None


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
    "whatsapp": ("start whatsapp:", "WhatsApp.exe"),
    "mail": ("start https://mail.google.com", "chrome.exe"),
    "gmail": ("start https://mail.google.com", "chrome.exe"),
}

WEBSITE_ALLOWLIST = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com",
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
        if launch_cmd.startswith("start "):
            os.system(launch_cmd)
        else:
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
    pg = _get_pyautogui()
    if pg is None:
        return "Volume control sirf local Windows PC par kaam karta hai."
    mode = action.lower().strip()
    if mode in ("up", "increase", "badhao"):
        for _ in range(5):
            pg.press("volumeup")
        return "Volume badha diya hai."
    if mode in ("down", "decrease", "kam"):
        for _ in range(5):
            pg.press("volumedown")
        return "Volume kam kar diya hai."
    if mode in ("mute", "unmute", "chup"):
        pg.press("volumemute")
        return "Volume mute ya unmute toggle kar diya hai."
    return "Volume ke liye up, down, ya mute bolein."


def take_screenshot() -> str:
    pg = _get_pyautogui()
    if pg is None:
        return "Screenshot sirf local PC par kaam karta hai."
    SCREENSHOTS_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_path = SCREENSHOTS_DIR / f"screenshot_{timestamp}.png"
    image = pg.screenshot()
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


def save_fact(key: str = "", value: str = "") -> str:
    if not key.strip() or not value.strip():
        return "Mujhe samajh nahi aaya kya yaad rakhna hai."
    db_save_fact(key.strip(), value.strip())
    return f"Yaad rakh liya: {key.strip()} = {value.strip()}."


def get_system_info() -> str:
    """Return RAM, disk, and battery status on Windows without extra dependencies."""
    parts: list[str] = []
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        mem = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total_gb = mem.ullTotalPhys / (1024 ** 3)
            avail_gb = mem.ullAvailPhys / (1024 ** 3)
            parts.append(f"RAM {mem.dwMemoryLoad}% used ({avail_gb:.1f} GB free of {total_gb:.1f} GB)")
    except Exception:
        pass

    try:
        usage = shutil.disk_usage(".")
        free_gb = usage.free / (1024 ** 3)
        total_gb = usage.total / (1024 ** 3)
        parts.append(f"Disk {free_gb:.1f} GB free of {total_gb:.1f} GB")
    except Exception:
        pass

    try:
        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        pwr = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(pwr)) and pwr.BatteryLifePercent <= 100:
            charging = "charging" if pwr.ACLineStatus == 1 else "on battery"
            parts.append(f"Battery {pwr.BatteryLifePercent}% ({charging})")
    except Exception:
        pass

    return "System status: " + ", ".join(parts) + "." if parts else "System info abhi available nahi hai."


def analyze_screen(question: str = "Describe what is currently visible on the screen briefly.") -> str:
    """Capture the current screen and analyze it with Groq Vision."""
    pg = _get_pyautogui()
    if pg is None:
        return "Screen vision sirf local PC par kaam karta hai."
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return "Screen analyze karne ke liye GROQ_API_KEY chahiye."
    try:
        screenshot = pg.screenshot()
        screenshot.thumbnail((1280, 720))
        buf = BytesIO()
        screenshot.save(buf, format="JPEG", quality=80)
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

        client = Groq(api_key=api_key)
        resp = client.chat.completions.create(
            model="meta-llama/llama-4-scout-17b-16e-instruct",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": f"Answer briefly in 1-3 plain sentences (no markdown): {question}"},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }
            ],
            temperature=0.2,
            max_tokens=220,
        )
        return (resp.choices[0].message.content or "").strip() or "Screen analyze ho gayi."
    except Exception as e:
        return f"Screen analyze karne mein error aaya: {e}"


def _resolve_contact_value(contact: str, kind: str) -> str:
    """Resolve a contact name from saved facts (e.g. rahul_phone, rahul_email) or direct value."""
    raw = contact.strip()
    if not raw:
        return ""
    facts = get_all_facts()
    key_base = raw.lower().replace(" ", "_")
    candidates = [
        key_base,
        f"{key_base}_{kind}",
        f"{kind}_{key_base}",
        f"whatsapp_{key_base}" if kind == "phone" else f"mail_{key_base}",
    ]
    for cand in candidates:
        if cand in facts:
            return facts[cand].strip()
    return raw


def send_whatsapp(contact: str = "", message: str = "") -> str:
    """Open WhatsApp chat for contact/number and send message."""
    if not contact.strip() or not message.strip():
        return "WhatsApp message bhejne ke liye contact/number aur message dono batayein."

    resolved = _resolve_contact_value(contact, "phone")
    digits = re.sub(r"\D", "", resolved)
    if len(digits) == 10:
        digits = "91" + digits

    pg = _get_pyautogui()
    if pg is None:
        return "WhatsApp automation sirf local PC par kaam karta hai."

    try:
        if len(digits) >= 10:
            encoded = urllib.parse.quote(message.strip())
            webbrowser.open(f"whatsapp://send?phone={digits}&text={encoded}")
            time.sleep(3.5)
            pg.press("enter")
            return f"WhatsApp message {contact} ko bhej diya hai: {message.strip()}"

        # Fallback: search contact by name inside WhatsApp Desktop
        os.system("start whatsapp:")
        time.sleep(2.5)
        pg.hotkey("ctrl", "f")
        time.sleep(0.5)
        pg.write(contact.strip(), interval=0.04)
        time.sleep(1.2)
        pg.press("enter")
        time.sleep(0.8)
        pg.write(message.strip(), interval=0.03)
        time.sleep(0.4)
        pg.press("enter")
        return f"WhatsApp par {contact} ko message bhej diya hai: {message.strip()}"
    except Exception as e:
        return f"WhatsApp message bhejne mein error aaya: {e}"


def check_whatsapp() -> str:
    """Open WhatsApp and summarize who sent recent/unread messages via Screen Vision."""
    try:
        os.system("start whatsapp:")
        time.sleep(3.0)
        return analyze_screen(
            "Check the WhatsApp window and tell me clearly which contacts have unread or latest messages and what the latest message says."
        )
    except Exception as e:
        return f"WhatsApp check karne mein error aaya: {e}"


def _decode_mime_header(value: str) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for text, charset in parts:
        if isinstance(text, bytes):
            decoded.append(text.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(text)
    return "".join(decoded).strip()


def send_email(to: str = "", subject: str = "Message from Nova AI", body: str = "") -> str:
    """Send an email using EMAIL_ADDRESS and EMAIL_APP_PASSWORD from .env."""
    sender = os.getenv("EMAIL_ADDRESS", "").strip()
    password = os.getenv("EMAIL_APP_PASSWORD", "").strip()
    smtp_server = os.getenv("EMAIL_SMTP_SERVER", "smtp.gmail.com").strip()
    if not sender or not password:
        return "Email bhejne ke liye .env file mein EMAIL_ADDRESS aur EMAIL_APP_PASSWORD add karein."

    recipient = _resolve_contact_value(to, "email")
    if "@" not in recipient:
        return f"Mujhe {to} ka email address nahi mila. Pehle bolein: Remember {to} email is <email@example.com>."
    if not body.strip():
        return "Email mein kya likhna hai?"

    try:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = recipient
        msg["Subject"] = subject.strip() or "Message from Nova AI"
        msg.set_content(body.strip())

        with smtplib.SMTP_SSL(smtp_server, 465, timeout=15) as server:
            server.login(sender, password)
            server.send_message(msg)
        return f"Email {recipient} ko bhej diya hai."
    except Exception as e:
        return f"Email bhejne mein error aaya: {e}"


def check_emails(limit: int = 5) -> str:
    """Check recent/unread emails from inbox using IMAP."""
    sender = os.getenv("EMAIL_ADDRESS", "").strip()
    password = os.getenv("EMAIL_APP_PASSWORD", "").strip()
    imap_server = os.getenv("EMAIL_IMAP_SERVER", "imap.gmail.com").strip()
    if not sender or not password:
        return "Emails check karne ke liye .env file mein EMAIL_ADDRESS aur EMAIL_APP_PASSWORD add karein."

    try:
        with imaplib.IMAP4_SSL(imap_server) as mail:
            mail.login(sender, password)
            mail.select("INBOX")
            _, data = mail.search(None, "UNSEEN")
            ids = data[0].split()
            label = "unread"
            if not ids:
                _, data = mail.search(None, "ALL")
                ids = data[0].split()
                label = "recent"
            if not ids:
                return "Aapke inbox mein koi email nahi hai."

            latest_ids = ids[-limit:]
            summaries = []
            for msg_id in reversed(latest_ids):
                _, msg_data = mail.fetch(msg_id, "(RFC822.HEADER)")
                raw_header = msg_data[0][1]
                parsed = email.message_from_bytes(raw_header)
                from_hdr = _decode_mime_header(parsed.get("From", "Unknown"))
                subj_hdr = _decode_mime_header(parsed.get("Subject", "(No Subject)"))
                summaries.append(f"{from_hdr} — {subj_hdr}")

            return f"Aapke {len(summaries)} {label} emails hain: " + "; ".join(summaries)
    except Exception as e:
        return f"Emails check karne mein error aaya: {e}"


ALLOWED_ACTIONS = {
    "open_app": open_app,
    "close_app": close_app,
    "open_website": open_website,
    "search_google": search_google,
    "search_youtube": search_youtube,
    "control_volume": control_volume,
    "take_screenshot": take_screenshot,
    "analyze_screen": analyze_screen,
    "get_system_info": get_system_info,
    "create_folder": create_folder,
    "create_file": create_file,
    "delete_file": delete_file,
    "shutdown_pc": shutdown_pc,
    "get_time_date": get_time_date,
    "save_note": save_note,
    "get_notes": get_notes,
    "save_reminder": save_reminder,
    "get_reminders": get_reminders,
    "save_fact": save_fact,
    "send_whatsapp": send_whatsapp,
    "check_whatsapp": check_whatsapp,
    "send_email": send_email,
    "check_emails": check_emails,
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