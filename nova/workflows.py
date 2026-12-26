"""Multi-step workflows (macros) and folder auto-organization for Nova."""
import json
import shutil
from pathlib import Path
from nova.logger import nova_log

WORKFLOWS_FILE = Path("workflows.json")
ORGANIZE_HISTORY_FILE = Path(".nova_organize_history.json")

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


def organize_folder(folder: str = "Downloads", preview: bool = False) -> str:
    """Sort files in a target user folder (default Downloads) into category subfolders, with preview and undo support."""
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

    planned: list[tuple[Path, Path, str]] = []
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
        dest_file = dest_dir / item.name
        if dest_file.exists():
            stem = item.stem
            counter = 1
            while (dest_dir / f"{stem}_{counter}{ext}").exists():
                counter += 1
            dest_file = dest_dir / f"{stem}_{counter}{ext}"
        planned.append((item, dest_file, dest_cat))

    if not planned:
        return f"'{target.name}' folder mein organize karne ke liye koi nayi file nahi mili."

    if preview:
        sample = ", ".join(f"{src.name} -> {cat}/" for src, _, cat in planned[:10])
        more = f" (+{len(planned) - 10} more)" if len(planned) > 10 else ""
        return f"Preview ({len(planned)} files in {target.name}): {sample}{more}"

    history_batch: list[dict[str, str]] = []
    moved = 0
    for src, dest_file, _ in planned:
        dest_file.parent.mkdir(exist_ok=True)
        try:
            shutil.move(str(src), str(dest_file))
            history_batch.append({"src": str(src), "dest": str(dest_file)})
            moved += 1
        except Exception as e:
            nova_log.warning(f"Could not move {src.name}: {e}")

    if history_batch:
        ORGANIZE_HISTORY_FILE.write_text(json.dumps(history_batch, indent=2), encoding="utf-8")

    if moved == 0:
        return f"'{target.name}' folder mein koi file move nahi ho paayi."
    return f"'{target.name}' folder ki {moved} files organize kar di gayi hain (undo available)."


def undo_organize() -> str:
    """Undo the most recent organize_folder operation."""
    if not ORGANIZE_HISTORY_FILE.exists():
        return "Undo karne ke liye koi recent organize history nahi mili."
    try:
        batch = json.loads(ORGANIZE_HISTORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return "Organize history file read nahi ho paayi."
    if not isinstance(batch, list) or not batch:
        return "Undo karne ke liye koi file record nahi mila."

    restored = 0
    for entry in reversed(batch):
        src = Path(entry.get("src", ""))
        dest = Path(entry.get("dest", ""))
        if dest.exists() and src.parent.exists():
            try:
                shutil.move(str(dest), str(src))
                restored += 1
            except Exception as e:
                nova_log.warning(f"Undo move failed for {dest}: {e}")
    ORGANIZE_HISTORY_FILE.unlink(missing_ok=True)
    return f"{restored} files wapas original location par restore kar di gayi hain."
