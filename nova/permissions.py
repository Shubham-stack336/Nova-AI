"""Per-user capability permissions panel & gatekeeper for Nova AI."""
import json
from nova.memory import _execute, _ph

DEFAULT_PERMISSIONS: dict[str, bool] = {
    "system_controls": True,
    "file_access": True,
    "coding_helper": True,
    "messaging": True,
    "screen_vision": True,
    "study_tools": True,
}

ACTION_CAPABILITY_MAP: dict[str, str] = {
    "open_app": "system_controls",
    "close_app": "system_controls",
    "control_volume": "system_controls",
    "control_brightness": "system_controls",
    "lock_pc": "system_controls",
    "shutdown_pc": "system_controls",
    "get_system_info": "system_controls",
    "window_control": "system_controls",
    "take_screenshot": "screen_vision",
    "analyze_screen": "screen_vision",
    "explain_screen_error": "screen_vision",
    "create_folder": "file_access",
    "create_file": "file_access",
    "delete_file": "file_access",
    "find_file": "file_access",
    "open_file": "file_access",
    "organize_folder": "file_access",
    "undo_organize": "file_access",
    "query_docs": "file_access",
    "write_code": "coding_helper",
    "open_project": "coding_helper",
    "run_code": "coding_helper",
    "explain_code_error": "coding_helper",
    "send_whatsapp": "messaging",
    "check_whatsapp": "messaging",
    "send_email": "messaging",
    "check_emails": "messaging",
    "check_messages": "messaging",
    "add_study_task": "study_tools",
    "get_study_plan": "study_tools",
    "generate_quiz": "study_tools",
    "log_study_progress": "study_tools",
}


def _ensure_table() -> None:
    _execute(
        """
        CREATE TABLE IF NOT EXISTS user_permissions (
            user_id TEXT PRIMARY KEY,
            perms_json TEXT NOT NULL
        )
        """
    )


def get_permissions(user_id: str = "default") -> dict[str, bool]:
    _ensure_table()
    p = _ph()
    row = _execute(
        f"SELECT perms_json FROM user_permissions WHERE user_id = {p}",
        (user_id or "default",),
        fetch="one",
    )
    perms = dict(DEFAULT_PERMISSIONS)
    if row and row["perms_json"]:
        try:
            saved = json.loads(row["perms_json"])
            if isinstance(saved, dict):
                for k in DEFAULT_PERMISSIONS:
                    if k in saved:
                        perms[k] = bool(saved[k])
        except Exception:
            pass
    return perms


def set_permissions(updates: dict[str, bool], user_id: str = "default") -> dict[str, bool]:
    _ensure_table()
    current = get_permissions(user_id)
    for k, v in updates.items():
        if k in DEFAULT_PERMISSIONS:
            current[k] = bool(v)
    p = _ph()
    _execute(
        f"""
        INSERT INTO user_permissions (user_id, perms_json)
        VALUES ({p}, {p})
        ON CONFLICT(user_id) DO UPDATE SET perms_json=excluded.perms_json
        """,
        (user_id or "default", json.dumps(current)),
    )
    return current


def is_action_allowed(action_name: str, user_id: str = "default") -> tuple[bool, str]:
    cap = ACTION_CAPABILITY_MAP.get(action_name)
    if not cap:
        return True, ""
    perms = get_permissions(user_id)
    if not perms.get(cap, True):
        return False, f"Permission '{cap}' abhi disabled hai. Permissions panel se enable karein."
    return True, ""
