"""Multi-step workflows (macros) and folder auto-organization for Nova."""
import json
import shutil
from pathlib import Path
from nova.logger import nova_log

WORKFLOWS_FILE = Path("workflows.json")

DEFAULT_WORKFLOWS: dict[str, list[dict]] = {
    "work_mode": [
        {"action": "open_app", "params": {"app": "vscode"}},
        {"action": "open_app", "params": {"app": "chrome"}},
        {"action": "open_website", "params": {"site": "github"}},
    ],
    "study_mode": [
        {"action": "open_app", "params": {"app": "chrome"}},
        {"action": "open_website", "params": {"site": "chatgpt"}},
        {"action": "open_app", "params": {"app": "notepad"}},
    ],
    "relax_mode": [
        {"action": "play_youtube", "params": {"query": "lofi chill beats"}},
    ],
    "morning_routine": [
        {"action": "get_time_date", "params": {}},
        {"action": "get_reminders", "params": {}},
        {"action": "check_emails", "params": {"limit": 3}},
    ],
}

FILE_CATEGORIES: dict[str, set[str]] = {
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".csv", ".xlsx", ".xls", ".pptx", ".ppt"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Installers": {".exe", ".msi", ".msix", ".bat"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".yml", ".yaml", ".sql"},
}


def load_workflows() -> dict[str, list[dict]]:
    workflows = dict(DEFAULT_WORKFLOWS)
    if WORKFLOWS_FILE.exists():
        try:
            custom = json.loads(WORKFLOWS_FILE.read_text(encoding="utf-8"))
            if isinstance(custom, dict):
                for k, v in custom.items():
                    if isinstance(v, list):
                        workflows[k.lower().strip()] = v
        except Exception as e:
            nova_log.warning(f"Failed to load workflows.json: {e}")
    return workflows


def save_workflow(name: str, steps: list[dict]) -> str:
    key = name.lower().strip().replace(" ", "_")
    if not key:
        return "Workflow ka naam batayein."
    custom: dict = {}
    if WORKFLOWS_FILE.exists():
        try:
            custom = json.loads(WORKFLOWS_FILE.read_text(encoding="utf-8"))
        except Exception:
            custom = {}
    custom[key] = steps
    WORKFLOWS_FILE.write_text(json.dumps(custom, indent=2), encoding="utf-8")
    return f"Workflow '{key}' save ho gaya hai ({len(steps)} steps)."


def list_workflows() -> str:
    workflows = load_workflows()
    names = ", ".join(sorted(workflows.keys()))
    return f"Available workflows: {names}"


def organize_folder(folder: str = "Downloads") -> str:
    """Sort files in a target user folder (default Downloads) into category subfolders."""
    raw = (folder or "Downloads").strip()
    target = Path(raw)
    if not target.is_absolute():
        candidate = Path.home() / raw
        if candidate.exists():
            target = candidate
        else:
            target = Path("workspace") / raw

    if not target.exists() or not target.is_dir():
        return f"Folder '{raw}' nahi mila."

    moved = 0
    for item in list(target.iterdir()):
        if not item.is_file() or item.name.startswith("."):
            continue
        ext = item.suffix.lower()
        dest_cat = "Others"
        for cat, exts in FILE_CATEGORIES.items():
            if ext in exts:
                dest_cat = cat
                break
        dest_dir = target / dest_cat
        dest_dir.mkdir(exist_ok=True)
        dest_file = dest_dir / item.name
        if dest_file.exists():
            stem = item.stem
            counter = 1
            while (dest_dir / f"{stem}_{counter}{ext}").exists():
                counter += 1
            dest_file = dest_dir / f"{stem}_{counter}{ext}"
        try:
            shutil.move(str(item), str(dest_file))
            moved += 1
        except Exception as e:
            nova_log.warning(f"Could not move {item.name}: {e}")

    if moved == 0:
        return f"'{target.name}' folder mein organize karne ke liye koi nayi file nahi mili."
    return f"'{target.name}' folder ki {moved} files unke categories mein organize kar di gayi hain."
