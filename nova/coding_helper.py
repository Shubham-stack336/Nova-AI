"""Coding helper actions for Nova AI: open projects, run code safely, and explain errors."""
import os
from pathlib import Path
import platform
import shutil
import subprocess


def open_project(path_or_name: str = "") -> str:
    """Open a project folder in VS Code (or default file explorer if VS Code is missing)."""
    raw = (path_or_name or "").strip()
    if not raw:
        target = Path.cwd()
    else:
        p = Path(raw)
        if p.exists():
            target = p
        else:
            candidates = [
                Path.cwd() / raw,
                Path.home() / "Desktop" / raw,
                Path.home() / "Documents" / raw,
                Path("workspace") / raw,
            ]
            target = next((c for c in candidates if c.exists()), Path.cwd())

    code_bin = shutil.which("code")
    if code_bin:
        subprocess.Popen([code_bin, str(target)], shell=False)
        return f"VS Code mein project khol diya hai: {target}"
    if platform.system() == "Windows":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])
    return f"Project folder khol diya hai: {target}"


def run_code(filename: str = "", timeout_sec: int = 10) -> str:
    """Run a Python or JS file in workspace/ (or current folder) and return stdout/stderr."""
    name = (filename or "").strip()
    if not name:
        return "Kaunsi code file run karni hai?"
    p = Path(name)
    if not p.exists():
        p = Path("workspace") / name
    if not p.exists() or not p.is_file():
        return f"File '{filename}' nahi mili."

    ext = p.suffix.lower()
    if ext == ".py":
        cmd = ["python", str(p)]
    elif ext == ".js":
        node_bin = shutil.which("node")
        if not node_bin:
            return "Node.js installed nahi mila."
        cmd = [node_bin, str(p)]
    else:
        return f"Abhi sirf .py aur .js files run ho sakti hain ({ext} supported nahi hai)."

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(2, int(timeout_sec)))
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode == 0:
            return f"Run success ({p.name}): {out[:1200] or '(no output)'}"
        return f"Run error ({p.name}, exit {proc.returncode}): {err[:1200] or out[:800]}"
    except subprocess.TimeoutExpired:
        return f"Code execution {timeout_sec}s ke baad timeout ho gaya."
    except Exception as e:
        return f"Code run karne mein error aaya: {e}"


def explain_code_error(error_text: str = "") -> str:
    """Provide a concise explanation and fix hint for a Python/JS traceback or error."""
    err = (error_text or "").strip()
    if not err:
        return "Error message ya traceback paste karein taaki main explain kar sakoon."

    hints = {
        "ModuleNotFoundError": "Missing Python package hai. 'pip install <package>' chalayein ya sahi virtualenv activate karein.",
        "ImportError": "Module ya symbol import nahi ho pa raha — circular import ya galat module name check karein.",
        "SyntaxError": "Code syntax galat hai (missing colon, bracket, ya quote). Error line ke upar wali line bhi check karein.",
        "IndentationError": "Spaces aur tabs mix ho gaye hain ya block indentation galat hai.",
        "KeyError": "Dictionary mein woh key exist nahi karti — .get(key) use karein.",
        "TypeError": "Galat data type ya galat number of arguments pass kiye gaye hain.",
        "AttributeError": "Object par woh method/property exist nahi karti (ya variable None ho sakta hai).",
        "401": "Authentication token missing ya invalid hai. Login / API key check karein.",
        "404": "Requested URL, route, ya model nahi mila.",
        "429": "Rate limit exceed ho gayi hai. Thodi der baad retry karein.",
    }
    for key, msg in hints.items():
        if key.lower() in err.lower():
            return f"{key} detected: {msg}"
    return f"Error summary: {err[:300]}. Stack trace ki aakhri line aur uske upar ki file/line number check karein."
