"""Startup health checks for Nova AI (microphone, internet, API keys, TTS, and apps)."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import shutil
import socket

from dotenv import load_dotenv

load_dotenv()


def check_microphone() -> dict:
    try:
        import speech_recognition as sr
    except Exception as e:
        return {"ok": False, "detail": f"SpeechRecognition unavailable: {e}", "devices": 0}
    try:
        names = sr.Microphone.list_microphone_names()
        count = len(names) if names else 0
        if count == 0:
            return {"ok": False, "detail": "No microphone detected", "devices": 0}
        return {"ok": True, "detail": f"{count} mic device(s) detected", "devices": count}
    except Exception as e:
        return {"ok": False, "detail": f"Microphone check failed: {e}", "devices": 0}


def check_internet(timeout: float = 2.5) -> dict:
    for host, port in (("1.1.1.1", 53), ("8.8.8.8", 53), ("api.groq.com", 443)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return {"ok": True, "detail": f"Reachable ({host}:{port})"}
        except OSError:
            continue
    return {"ok": False, "detail": "No internet connection detected"}


def check_api_keys() -> dict:
    groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
    has_groq = bool(groq_key) and len(groq_key) > 10
    has_gmail_oauth = Path("credentials.json").exists()
    has_imap = bool(os.getenv("EMAIL_ADDRESS", "").strip() and os.getenv("EMAIL_APP_PASSWORD", "").strip())
    has_telegram = bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip())
    detail_parts = [f"GROQ={'ok' if has_groq else 'MISSING'}"]
    if has_gmail_oauth:
        detail_parts.append("GmailOAuth=ok")
    elif has_imap:
        detail_parts.append("IMAP=ok")
    if has_telegram:
        detail_parts.append("Telegram=ok")
    return {
        "ok": has_groq,
        "detail": ", ".join(detail_parts),
        "groq_configured": has_groq,
        "email_configured": has_gmail_oauth or has_imap,
        "telegram_configured": has_telegram,
    }


def check_tts() -> dict:
    has_edge = _can_import("edge_tts")
    has_pygame = _can_import("pygame")
    has_pyttsx3 = _can_import("pyttsx3")
    ok = (has_edge and has_pygame) or has_pyttsx3
    return {
        "ok": ok,
        "detail": f"edge_tts={has_edge}, pygame={has_pygame}, pyttsx3={has_pyttsx3}",
        "edge_tts": has_edge and has_pygame,
        "offline_tts": has_pyttsx3,
    }


def check_apps() -> dict:
    from nova.actions import APP_ALLOWLIST, _find_installed_app, _is_whatsapp_desktop_installed

    sys_name = platform.system()
    found: list[str] = []
    missing: list[str] = []
    for key, (launch_cmd, exe_name) in APP_ALLOWLIST.items():
        if key in ("mail", "gmail"):
            continue
        if key == "whatsapp":
            if (sys_name == "Windows" and _is_whatsapp_desktop_installed()) or shutil.which("whatsapp"):
                found.append(key)
            else:
                missing.append(f"{key}(web-fallback)")
            continue
        if sys_name == "Windows":
            resolved = _find_installed_app(exe_name) or _find_installed_app(launch_cmd)
            if resolved:
                found.append(key)
            else:
                missing.append(key)
        else:
            if shutil.which(exe_name.replace(".exe", "").lower()) or shutil.which(launch_cmd):
                found.append(key)
            else:
                missing.append(key)
    return {
        "ok": len(found) > 0,
        "detail": f"{len(found)} app(s) ready" + (f"; missing/web: {', '.join(missing)}" if missing else ""),
        "found": found,
        "missing": missing,
    }


def _can_import(module_name: str) -> bool:
    try:
        __import__(module_name)
        return True
    except Exception:
        return False


def run_health_check(include_apps: bool = True) -> dict:
    checks = {
        "microphone": check_microphone(),
        "internet": check_internet(),
        "api_keys": check_api_keys(),
        "tts": check_tts(),
    }
    if include_apps:
        checks["apps"] = check_apps()

    critical = ("internet", "api_keys", "tts")
    all_ok = all(checks[k]["ok"] for k in critical if k in checks)
    warnings = [k for k, v in checks.items() if not v["ok"]]
    summary = "All systems healthy." if not warnings else f"Issues in: {', '.join(warnings)}"
    return {
        "ok": all_ok,
        "warnings": warnings,
        "summary": summary,
        "checks": checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def format_health_report(report: dict) -> str:
    lines = [f"Health Check: {report['summary']}"]
    for name, info in report.get("checks", {}).items():
        mark = "OK" if info.get("ok") else "WARN"
        lines.append(f"  [{mark}] {name}: {info.get('detail', '')}")
    return "\n".join(lines)
