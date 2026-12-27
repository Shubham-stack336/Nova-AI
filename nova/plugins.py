"""Modular plugin & native LLM tool-calling registry for Nova AI."""
from typing import Any, Callable
from nova.actions import ALLOWED_ACTIONS, RISKY_ACTIONS

_PLUGIN_TOOLS: dict[str, dict[str, Any]] = {}


def register_tool(
    name: str,
    description: str,
    parameters: dict[str, Any],
    handler: Callable[..., str] | None = None,
    risky: bool = False,
) -> None:
    """Register a tool schema (and optional handler into ALLOWED_ACTIONS)."""
    if handler is not None:
        ALLOWED_ACTIONS[name] = handler
    if risky:
        RISKY_ACTIONS.add(name)
    _PLUGIN_TOOLS[name] = {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }


def _obj(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required or [],
    }


def _register_builtin_tools() -> None:
    specs = [
        ("open_app", "Open an application on the user's laptop.", _obj({"app": {"type": "string"}}, ["app"]), False),
        ("close_app", "Close a running application.", _obj({"app": {"type": "string"}}, ["app"]), False),
        ("open_website", "Open a website in the browser.", _obj({"site": {"type": "string"}}, ["site"]), False),
        ("search_google", "Search Google for a query.", _obj({"query": {"type": "string"}}, ["query"]), False),
        ("search_youtube", "Search YouTube for videos.", _obj({"query": {"type": "string"}}, ["query"]), False),
        ("play_youtube", "Play a video or song on YouTube.", _obj({"query": {"type": "string"}}, ["query"]), False),
        ("control_volume", "Adjust system volume (up, down, mute).", _obj({"action": {"type": "string", "enum": ["up", "down", "mute"]}}, ["action"]), False),
        ("take_screenshot", "Capture a screenshot of the laptop screen.", _obj({}), False),
        ("analyze_screen", "Analyze what is currently visible on the laptop screen.", _obj({"question": {"type": "string"}}), False),
        ("get_system_info", "Get CPU/RAM/disk/battery info.", _obj({}), False),
        ("create_folder", "Create a folder in workspace.", _obj({"name": {"type": "string"}}, ["name"]), False),
        ("create_file", "Create a file in workspace.", _obj({"name": {"type": "string"}, "content": {"type": "string"}}, ["name"]), False),
        ("delete_file", "Delete a file from workspace (requires confirmation).", _obj({"name": {"type": "string"}}, ["name"]), True),
        ("shutdown_pc", "Shut down the laptop (requires confirmation).", _obj({}), True),
        ("get_time_date", "Get current time and date.", _obj({}), False),
        ("save_note", "Save a personal note.", _obj({"content": {"type": "string"}}, ["content"]), False),
        ("get_notes", "List saved notes.", _obj({}), False),
        ("save_reminder", "Save a reminder or alarm with optional time.", _obj({"text": {"type": "string"}, "time": {"type": "string"}}, ["text"]), False),
        ("get_reminders", "List saved reminders.", _obj({}), False),
        ("save_fact", "Remember a user preference or fact.", _obj({"key": {"type": "string"}, "value": {"type": "string"}}, ["key", "value"]), False),
        ("send_whatsapp", "Send a WhatsApp message (requires confirmation).", _obj({"contact": {"type": "string"}, "message": {"type": "string"}}, ["contact", "message"]), True),
        ("check_whatsapp", "Check recent WhatsApp messages.", _obj({}), False),
        ("send_email", "Send an email via Gmail (requires confirmation).", _obj({"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}, ["to", "body"]), True),
        ("check_emails", "Check recent inbox emails.", _obj({"limit": {"type": "integer"}}, []), False),
        ("check_messages", "Check both WhatsApp and Email.", _obj({}), False),
        ("write_code", "Write code to a file in workspace.", _obj({"filename": {"type": "string"}, "code": {"type": "string"}}, ["filename", "code"]), False),
        ("get_clipboard", "Read text from clipboard.", _obj({}), False),
        ("set_clipboard", "Copy text to clipboard.", _obj({"text": {"type": "string"}}, ["text"]), False),
        ("window_control", "Manage open windows (list, focus, minimize_all, switch, maximize, minimize).", _obj({"action": {"type": "string"}, "target": {"type": "string"}}, ["action"]), False),
        ("run_workflow", "Run a saved multi-step routine such as work_mode or study_mode.", _obj({"name": {"type": "string"}}, ["name"]), False),
        ("list_workflows", "List all available workflows/routines.", _obj({}), False),
        ("organize_folder", "Organize files in Downloads or another folder by type (requires confirmation).", _obj({"folder": {"type": "string"}}), True),
        ("web_search", "Search the live web for news, weather, or facts.", _obj({"query": {"type": "string"}}, ["query"]), False),
        ("query_docs", "Search and summarize local workspace/docs files and PDFs.", _obj({"query": {"type": "string"}, "folder": {"type": "string"}}, ["query"]), False),
        ("get_calendar_events", "List upcoming Google Calendar events.", _obj({"max_results": {"type": "integer"}}), False),
        ("create_calendar_event", "Schedule a Google Calendar event.", _obj({"summary": {"type": "string"}, "start_iso": {"type": "string"}, "duration_minutes": {"type": "integer"}}, ["summary"]), False),
        ("morning_briefing", "Get daily briefing with time, reminders, calendar, and emails.", _obj({}), False),
        ("find_file", "Find files across Desktop, Documents, Downloads, and workspace.", _obj({"query": {"type": "string"}, "folder": {"type": "string"}}, ["query"]), False),
        ("open_file", "Open a file by name or path.", _obj({"name": {"type": "string"}}, ["name"]), False),
        ("explain_screen_error", "Capture the screen and explain any visible error with a fix.", _obj({}), False),
        ("control_brightness", "Set screen brightness percentage (5-100).", _obj({"level": {"type": "integer"}}, ["level"]), False),
        ("lock_pc", "Lock the laptop screen.", _obj({}), False),
        ("open_project", "Open a coding project folder in VS Code.", _obj({"path_or_name": {"type": "string"}}), False),
        ("run_code", "Run a Python or JS file and return output/errors (requires confirmation).", _obj({"filename": {"type": "string"}}, ["filename"]), True),
        ("explain_code_error", "Explain a code error or traceback and suggest a fix.", _obj({"error_text": {"type": "string"}}, ["error_text"]), False),
        ("undo_organize", "Undo the last organize_folder file moves.", _obj({}), False),
        ("add_study_task", "Add a study timetable item or DSA reminder.", _obj({"title": {"type": "string"}, "schedule": {"type": "string"}, "kind": {"type": "string"}}, ["title"]), False),
        ("get_study_plan", "Show study timetable, DSA tasks, and progress.", _obj({}), False),
        ("generate_quiz", "Generate a DSA/coding practice quiz question.", _obj({"topic": {"type": "string"}}), False),
        ("log_study_progress", "Mark a study topic or DSA task as completed.", _obj({"title_or_topic": {"type": "string"}}, ["title_or_topic"]), False),
        ("save_contact_nickname", "Remember a nickname or alias for an existing contact (e.g. name='Rahul Verma', nickname='bhai').", _obj({"name": {"type": "string"}, "nickname": {"type": "string"}}, ["name", "nickname"]), False),
    ]
    for name, desc, params, risky in specs:
        if name in ALLOWED_ACTIONS:
            register_tool(name, desc, params, risky=risky)


_register_builtin_tools()


def get_tool_schemas() -> list[dict[str, Any]]:
    return list(_PLUGIN_TOOLS.values())
