import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
import json
import os
import sys

if sys.stdout is None:
    sys.stdout = open("nova_background.log", "a", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = sys.stdout
import threading
import time
import webbrowser
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
import uvicorn

from nova.actions import RISKY_ACTIONS, execute_action, resolve_email_recipient, resolve_whatsapp_recipient
from nova.brain import NovaBrain
from nova.health import format_health_report, run_health_check
from nova.logger import log_event, nova_log
from nova.memory import (
    delete_fact,
    get_all_facts,
    get_due_reminders,
    get_recent_messages,
    init_db,
    list_notes,
    list_reminders,
    mark_reminder_triggered,
    save_fact,
    save_message,
)
from nova.observability import get_metrics_summary
from nova.permissions import get_permissions, is_action_allowed, set_permissions
from nova.knowledge import extract_uploaded_text
from nova.telegram_bridge import start_telegram_bridge
from nova.voice import BARGE_IN_WORDS, is_speaking, listen, speak, speak_async, stop_speaking
from nova.workflows import load_workflows, save_workflow

WAKE_WORDS = ("hello nova", "hello nov", "halo nova", "hlo nova", "hey nova", "hi nova", "nova start", "start nova", "wake up nova", "ओके नोवा", "हे नोवा", "हेलो नोवा")
SLEEP_WORDS = ("nova stop", "stop listening", "nova sleep", "go to sleep", "so jao", "nova exit", "exit nova", "no exit", "nova band", "band ho ja", "quit nova", "exit")
HARD_EXIT_WORDS = ("nova terminate permanently", "shutdown nova service")
CONFIRM_WORDS = (
    "yes", "yeah", "yep", "yup", "haan", "haa", "ha", "han", "huh",
    "uh huh", "uh-huh", "confirm", "kar do", "bhej do", "send",
    "sure", "ok", "okay", "ji", "theek hai", "thik hai",
)
DENY_WORDS = ("no", "nahi", "naa", "na", "cancel", "mat bhejo", "ruko", "don't")
SPEAK_RESULT_ACTIONS = {
    "get_time_date",
    "take_screenshot",
    "analyze_screen",
    "explain_screen_error",
    "explain_code_error",
    "get_system_info",
    "save_note",
    "get_notes",
    "save_reminder",
    "get_reminders",
    "save_fact",
    "send_whatsapp",
    "check_whatsapp",
    "send_email",
    "check_emails",
    "check_messages",
    "write_code",
    "play_youtube",
    "web_search",
    "query_docs",
    "find_file",
    "get_calendar_events",
    "create_calendar_event",
    "morning_briefing",
    "get_clipboard",
    "get_study_plan",
    "generate_quiz",
    "add_study_task",
    "log_study_progress",
    "list_workflows",
    "run_workflow",
    "undo_organize",
    "save_contact_nickname",
}

API_TOKEN = os.getenv("NOVA_API_TOKEN", "").strip()
IS_CLOUD = bool(os.getenv("RENDER") or os.getenv("PORT"))

state = {
    "status": "cloud" if IS_CLOUD else "starting",
    "is_awake": False,
    "health": {},
    "last_heard": "",
}
brain: NovaBrain | None = None
brain_error: str = ""
main_loop: asyncio.AbstractEventLoop | None = None
active_ws: set[WebSocket] = set()

# Lightweight query cache (Redis when REDIS_URL is set, in-memory TTL fallback) & rate limiter
_cache_mem: dict[str, tuple[float, str]] = {}
_cache_hits = 0
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_redis_client = None
if os.getenv("REDIS_URL"):
    try:
        import redis
        _redis_client = redis.from_url(os.getenv("REDIS_URL"), decode_responses=True)
    except Exception:
        _redis_client = None


def _check_rate_limit(client_ip: str, max_per_min: int = 30) -> None:
    now = time.time()
    q = _rate_buckets[client_ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= max_per_min:
        raise HTTPException(status_code=429, detail="Rate limit exceeded (max 30/min).")
    q.append(now)


def _cache_get(key: str) -> str | None:
    global _cache_hits
    if _redis_client is not None:
        try:
            val = _redis_client.get(f"nova:cache:{key}")
            if val:
                _cache_hits += 1
                return val
        except Exception:
            pass
    entry = _cache_mem.get(key)
    if entry and time.time() < entry[0]:
        _cache_hits += 1
        return entry[1]
    return None


def _cache_set(key: str, val: str, ttl: int = 60) -> None:
    if _redis_client is not None:
        try:
            _redis_client.setex(f"nova:cache:{key}", ttl, val)
            return
        except Exception:
            pass
    _cache_mem[key] = (time.time() + ttl, val)


def _verify_token(token: str | None) -> None:
    if API_TOKEN and token != API_TOKEN:
        raise HTTPException(status_code=401, detail="Invalid or missing X-Nova-Token")


def _build_status_payload() -> dict:
    return {
        "status": state["status"],
        "is_awake": state["is_awake"],
        "last_heard": state.get("last_heard", ""),
        "health": state.get("health", {}),
        "messages": get_recent_messages(limit=25),
        "notes": list_notes(limit=10),
        "reminders": [{"text": t, "time": tm} for t, tm in list_reminders(limit=10)],
        "facts": get_all_facts(),
    }


async def _broadcast_json(payload: dict) -> None:
    if not active_ws:
        return
    dead: list[WebSocket] = []
    for ws in list(active_ws):
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        active_ws.discard(ws)


def notify_clients(event_type: str = "state", extra: dict | None = None) -> None:
    """Thread-safe broadcast to all connected WebSocket clients."""
    if main_loop is None or not active_ws:
        return
    payload = {"type": event_type, **_build_status_payload()}
    if extra:
        payload.update(extra)
    asyncio.run_coroutine_threadsafe(_broadcast_json(payload), main_loop)


def set_status(new_status: str) -> None:
    state["status"] = new_status
    notify_clients("state")


def extract_wake_command(text: str) -> tuple[bool, str]:
    lowered = text.lower().strip()
    for wake in WAKE_WORDS:
        if wake in lowered:
            after_wake = lowered.split(wake, 1)[1].strip(" ,.!?")
            return True, after_wake
    return False, ""


pending_confirmation: dict | None = None
_ui_confirm_event = threading.Event()
_ui_confirm_result = {"approved": False}


def _is_confirmed(answer: str) -> bool:
    cleaned = answer.lower().strip(" .!?,")
    if not cleaned:
        return False
    if any(w == cleaned or f" {w} " in f" {cleaned} " for w in DENY_WORDS):
        return False
    return any(w == cleaned or w in cleaned for w in CONFIRM_WORDS)


def ask_confirmation(action: str, params: dict) -> bool:
    prompt_text = ""
    if action == "send_email":
        recipient, info = resolve_email_recipient(params.get("to", ""))
        if not recipient:
            set_status("speaking")
            speak(info)
            return False
        subj = params.get("subject", "Message from Nova AI")
        body = params.get("body", "")
        prompt_text = f"Kya main {info} ko subject '{subj}' ke saath yeh message bhejun: {body}?"
        set_status("speaking")
        speak(f"{prompt_text} Haan ya naa bolein.")
    elif action == "send_whatsapp":
        digits, info = resolve_whatsapp_recipient(params.get("contact", ""))
        if not digits:
            set_status("speaking")
            speak(info)
            return False
        body = params.get("message", "")
        prompt_text = f"Kya main WhatsApp par {info} ko yeh message bhejun: {body}?"
        set_status("speaking")
        speak(f"{prompt_text} Haan ya naa bolein.")
    else:
        target = params.get("name", "this item") if action == "delete_file" else "your PC"
        prompt_text = f"Are you sure you want to {action.replace('_', ' ')} {target}?"
        set_status("speaking")
        speak(f"Warning: {prompt_text} Say yes to confirm.")

    if active_ws:
        _ui_confirm_event.clear()
        _ui_confirm_result["approved"] = False
        notify_clients(
            "confirm_request",
            {"action": action, "params": params, "prompt": prompt_text},
        )
        if _ui_confirm_event.wait(timeout=20):
            return bool(_ui_confirm_result.get("approved", False))
        return False

    set_status("listening")
    answer = listen(prompt="Waiting for confirmation (haan/naa)...")
    if not answer.strip():
        answer = listen(prompt="Dubara bolein (haan/naa)...")
    nova_log.info(f"Confirmation heard for {action}: {answer!r}")
    return _is_confirmed(answer)


def _shutdown_now() -> None:
    def _exit_soon():
        time.sleep(1.0)
        os._exit(0)
    threading.Thread(target=_exit_soon, daemon=True).start()


def handle_command(command: str, async_speech: bool = False) -> str:
    """Process a command via NovaBrain and execute single or multi-step actions."""
    global pending_confirmation
    if brain is None:
        return brain_error or "NovaBrain is not initialized. Check GROQ_API_KEY."
    lowered = command.lower().strip(" .!?")
    if any(word in lowered for word in HARD_EXIT_WORDS):
        if IS_CLOUD:
            return "Cloud mode mein exit disabled hai."
        bye = "Goodbye, closing Nova."
        set_status("speaking")
        (speak_async if async_speech else speak)(bye)
        _shutdown_now()
        return bye
    if lowered in BARGE_IN_WORDS and is_speaking():
        stop_speaking()
        log_event("voice.barge_in", text=command)
        set_status("listening" if state["is_awake"] else "sleeping")
        return "Okay, stopped."
    if any(word in lowered for word in SLEEP_WORDS):
        state["is_awake"] = False
        stop_speaking()
        msg = "Okay, Nova band ho gayi hai. Dubara start karne ke liye Hello Nova bolein."
        set_status("speaking")
        (speak_async if async_speech else speak)(msg)
        set_status("sleeping")
        return msg

    if pending_confirmation is not None:
        pending = pending_confirmation
        pending_confirmation = None
        if _is_confirmed(lowered):
            result = execute_action(pending["action"], pending["params"])
        else:
            result = "Okay, message cancel kar diya hai."
        save_message("assistant", result)
        set_status("speaking")
        (speak_async if async_speech else speak)(result)
        notify_clients("reply", {"reply": result})
        return result
    notify_clients("thinking", {"command": command})
    decision = brain.think(command)
    actions = decision.get("actions") or [
        {"action": decision["action"], "params": decision["params"]}
    ]
    reply = decision["reply"]
    if IS_CLOUD:
        say = lambda _t: None
    else:
        say = speak_async if async_speech else speak

    results: list[str] = []
    _FAIL_MARKERS = ("error aaya", "nahi mila", "nahi mili", "duplicate send rok diya", "failed", "not found", "parameter")
    total_steps = len(actions)
    for idx, step in enumerate(actions, start=1):
        action = step["action"]
        params = step.get("params", {})

        if action in ("chat", "clarify", "unsupported"):
            set_status("speaking")
            say(reply)
            results.append(reply)
            continue

        allowed, perm_reason = is_action_allowed(action, "default")
        if not allowed:
            step_msg = f"Step {idx}/{total_steps} ({action}) blocked: {perm_reason}" if total_steps > 1 else perm_reason
            set_status("speaking")
            say(step_msg)
            results.append(step_msg)
            if total_steps > 1:
                break
            continue

        if action in RISKY_ACTIONS:
            if async_speech and action in ("send_email", "send_whatsapp"):
                if action == "send_email":
                    target_val, info = resolve_email_recipient(params.get("to", ""))
                    subj = params.get("subject", "Message from Nova AI")
                    body = params.get("body", "")
                    prompt_msg = f"Kya main {info} ko subject '{subj}' ke saath yeh message bhejun: {body}? Bhejne ke liye 'haan' bolein."
                else:
                    target_val, info = resolve_whatsapp_recipient(params.get("contact", ""))
                    body = params.get("message", "")
                    prompt_msg = f"Kya main WhatsApp par {info} ko yeh message bhejun: {body}? Bhejne ke liye 'haan' bolein."

                if not target_val:
                    say(info)
                    results.append(info)
                else:
                    pending_confirmation = {"action": action, "params": params}
                    save_message("assistant", prompt_msg)
                    set_status("speaking")
                    say(prompt_msg)
                    results.append(prompt_msg)
                continue
            if ask_confirmation(action, params):
                result = execute_action(action, params)
                brain.record_action_outcome(action, params, result)
                set_status("speaking")
                say(result)
                results.append(result)
            else:
                set_status("speaking")
                say("Okay, action cancelled.")
                results.append("Okay, action cancelled.")
                if total_steps > 1:
                    break
            continue

        if action not in SPEAK_RESULT_ACTIONS and total_steps == 1:
            set_status("speaking")
            say(reply)

        result = execute_action(action, params)
        brain.record_action_outcome(action, params, result)
        print(f"Action Result ({action}): {result}")

        low_res = str(result).lower()
        step_failed = any(m in low_res for m in _FAIL_MARKERS)
        if action in SPEAK_RESULT_ACTIONS or step_failed:
            set_status("speaking")
            say(result)
            results.append(result)
        else:
            results.append(result if "verified" in low_res else reply)

        if step_failed and total_steps > 1:
            fail_note = f"Step {idx}/{total_steps} ({action}) fail hua, isliye baaki steps rok diye."
            results.append(fail_note)
            say(fail_note)
            log_event("workflow.step_failed", step=idx, total=total_steps, action=action, reason=str(result)[:200])
            break

    final_reply = " ".join(r for r in results if r) or reply
    set_status("cloud" if IS_CLOUD else ("listening" if state["is_awake"] else "sleeping"))
    notify_clients("reply", {"reply": final_reply})
    return final_reply


def _on_voice_heard(text: str) -> None:
    state["last_heard"] = text
    notify_clients("heard", {"text": text})


def voice_loop() -> None:
    """Background thread that runs Nova's mic loop."""
    set_status("speaking")
    speak("Nova is ready. Say Hello Nova to wake me up.")

    while True:
        try:
            if not state["is_awake"]:
                set_status("sleeping")
                text = listen(prompt="Sleeping... (Say 'Hello Nova')", silent_errors=True, on_heard=_on_voice_heard)
                if not text:
                    continue
                woke, command = extract_wake_command(text)
                if not woke:
                    continue
                state["is_awake"] = True
                if not command:
                    set_status("speaking")
                    speak("Yes, I am listening.")
                    continue
            else:
                set_status("listening")
                command = listen(prompt="Listening...", on_heard=_on_voice_heard)
                if not command:
                    continue

            lowered = command.lower().strip(" .!?")
            if lowered in BARGE_IN_WORDS:
                stop_speaking()
                log_event("voice.barge_in", text=command)
                continue
            if any(word in lowered for word in HARD_EXIT_WORDS):
                set_status("speaking")
                speak("Goodbye, closing Nova.")
                os._exit(0)
            if any(word in lowered for word in SLEEP_WORDS):
                state["is_awake"] = False
                stop_speaking()
                set_status("speaking")
                speak("Okay, Nova band ho gayi hai. Dubara start karne ke liye Hello Nova bolein.")
                continue

            handle_command(command)
        except Exception as e:
            nova_log.error(f"Voice loop error: {e}")
            log_event("voice.loop_error", error=str(e))
            print(f"(Voice Loop Error: {e})")


def reminder_loop() -> None:
    """Background thread that proactively speaks due reminders."""
    while True:
        try:
            due_items = get_due_reminders()
            for item in due_items:
                mark_reminder_triggered(int(item["id"]))
                msg = f"Reminder: {item['text']}"
                save_message("assistant", msg)
                set_status("speaking")
                speak(msg)
                notify_clients("reminder_due", {"reminder": item["text"]})
                set_status("listening" if state["is_awake"] else "sleeping")
        except Exception as e:
            print(f"(Reminder Loop Error: {e})")
        time.sleep(10)


def hotkey_loop() -> None:
    """Register Ctrl+Space global hotkey on Windows to wake Nova immediately."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        MOD_CONTROL = 0x0002
        VK_SPACE = 0x20
        WM_HOTKEY = 0x0312
        HOTKEY_ID = 1
        if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL, VK_SPACE):
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                state["is_awake"] = True
                set_status("listening")
                speak_async("Yes, I am listening.")
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    except Exception as e:
        nova_log.warning(f"Global hotkey listener unavailable: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global brain, brain_error, main_loop
    main_loop = asyncio.get_running_loop()
    init_db()
    health = run_health_check(include_apps=not IS_CLOUD)
    state["health"] = health
    print(format_health_report(health))
    log_event("startup.health", ok=health["ok"], warnings=health["warnings"], summary=health["summary"])
    try:
        brain = NovaBrain()
    except Exception as e:
        brain_error = f"NovaBrain init error: {e}"
        print(brain_error)
        log_event("startup.brain_error", error=str(e))
    if not IS_CLOUD:
        threading.Thread(target=voice_loop, daemon=True).start()
        threading.Thread(target=hotkey_loop, daemon=True).start()
    threading.Thread(target=reminder_loop, daemon=True).start()
    start_telegram_bridge(handle_command)
    yield


app = FastAPI(title="Nova AI Assistant", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class CommandRequest(BaseModel):
    text: str


class FactRequest(BaseModel):
    key: str
    value: str


class ConfirmRequest(BaseModel):
    approved: bool


class WorkflowCreateRequest(BaseModel):
    name: str
    apps: str = ""
    steps: list[dict] = []


class PermissionsRequest(BaseModel):
    permissions: dict[str, bool]


@app.get("/")
def serve_ui():
    return FileResponse("frontend/index.html")


@app.get("/api/ping")
def ping_local():
    return {"ok": True, "service": "nova-local", "ts": int(time.time())}


@app.get("/api/status")
def get_status():
    return _build_status_payload()


@app.get("/api/health")
def get_health():
    health = run_health_check(include_apps=not IS_CLOUD)
    state["health"] = health
    return health


@app.get("/api/permissions")
def local_get_permissions():
    return {"permissions": get_permissions("default")}


@app.post("/api/permissions")
def local_set_permissions(req: PermissionsRequest, x_nova_token: str | None = Header(default=None)):
    _verify_token(x_nova_token)
    return {"permissions": set_permissions(req.permissions, "default")}


@app.get("/api/metrics")
def get_metrics():
    summary = get_metrics_summary()
    summary["cache_hits"] = _cache_hits
    summary["redis_enabled"] = _redis_client is not None
    return summary


@app.get("/api/memory")
def get_memory_snapshot():
    return {
        "facts": get_all_facts(),
        "notes": list_notes(limit=20),
        "reminders": [{"text": t, "time": tm} for t, tm in list_reminders(limit=20)],
        "workflows": sorted(load_workflows().keys()),
    }


@app.post("/api/memory/fact")
def upsert_fact(req: FactRequest, x_nova_token: str | None = Header(default=None)):
    _verify_token(x_nova_token)
    save_fact(req.key, req.value)
    return {"ok": True, "facts": get_all_facts()}


@app.post("/api/workflows")
def create_workflow_endpoint(req: WorkflowCreateRequest, x_nova_token: str | None = Header(default=None)):
    _verify_token(x_nova_token)
    steps = list(req.steps)
    if not steps and req.apps.strip():
        for raw in req.apps.split(","):
            item = raw.strip()
            if item:
                steps.append({"action": "open_app", "params": {"app": item.lower()}})
    msg = save_workflow(req.name, steps)
    return {"ok": True, "message": msg, "workflows": sorted(load_workflows().keys())}


@app.delete("/api/memory/fact/{key}")
def remove_fact(key: str, x_nova_token: str | None = Header(default=None)):
    _verify_token(x_nova_token)
    delete_fact(key)
    return {"ok": True, "facts": get_all_facts()}


@app.post("/api/confirm")
def submit_ui_confirmation(req: ConfirmRequest, x_nova_token: str | None = Header(default=None)):
    _verify_token(x_nova_token)
    _ui_confirm_result["approved"] = bool(req.approved)
    _ui_confirm_event.set()
    return {"ok": True, "approved": _ui_confirm_result["approved"]}


@app.post("/api/docs/summarize")
async def local_summarize_doc(
    file: UploadFile = File(...),
    question: str = Form(default="Summarize this document in 3-5 clear bullet points."),
    x_nova_token: str | None = Header(default=None),
):
    _verify_token(x_nova_token)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty file.")
    try:
        content = extract_uploaded_text(file.filename or "doc.txt", raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not content:
        raise HTTPException(status_code=400, detail="Could not extract readable text from file.")
    prompt = f"Document ({file.filename}):\n{content[:4500]}\n\nTask: {question}"
    reply = await asyncio.to_thread(handle_command, prompt, True)
    return {"reply": reply, "filename": file.filename}


@app.post("/api/command")
def send_command(
    req: CommandRequest,
    request: Request,
    x_nova_token: str | None = Header(default=None),
):
    _verify_token(x_nova_token)
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)
    text = req.text.strip()
    if not text:
        return {"reply": ""}
    cache_key = text.lower()
    cached = _cache_get(cache_key)
    if cached and len(text.split()) <= 5 and not any(
        w in cache_key
        for w in ("time", "screen", "note", "reminder", "whatsapp", "email", "open", "close", "briefing", "calendar", "workflow", "clipboard", "window", "search", "docs", "organize")
    ):
        return {"reply": cached, "cached": True}
    reply = handle_command(text, async_speech=True)
    _cache_set(cache_key, reply, ttl=60)
    return {"reply": reply}


@app.post("/api/command/stream")
async def stream_command(
    req: CommandRequest,
    request: Request,
    x_nova_token: str | None = Header(default=None),
):
    """Server-Sent Events (SSE) endpoint that streams Nova's reply token by token."""
    _verify_token(x_nova_token)
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)
    text = req.text.strip()

    async def event_gen():
        if not text:
            yield "data: {\"done\": true, \"reply\": \"\"}\n\n"
            return
        reply = await asyncio.to_thread(handle_command, text, True)
        for word in reply.split(" "):
            yield f"data: {json.dumps({'token': word + ' '})}\n\n"
            await asyncio.sleep(0.025)
        yield f"data: {json.dumps({'done': True, 'reply': reply})}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.post("/api/stop")
def stop_nova_action(x_nova_token: str | None = Header(default=None)):
    _verify_token(x_nova_token)
    stop_speaking()
    set_status("listening" if state["is_awake"] else "sleeping")
    return {"ok": True}


@app.post("/api/toggle-sleep")
def toggle_sleep(x_nova_token: str | None = Header(default=None)):
    _verify_token(x_nova_token)
    state["is_awake"] = not state["is_awake"]
    set_status("listening" if state["is_awake"] else "sleeping")
    return {"is_awake": state["is_awake"], "status": state["status"]}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str = ""):
    if API_TOKEN and token != API_TOKEN:
        await ws.close(code=4001)
        return
    await ws.accept()
    active_ws.add(ws)
    try:
        await ws.send_json({"type": "state", **_build_status_payload()})
        while True:
            data = await ws.receive_json()
            if data.get("type") == "command" and data.get("text"):
                text = str(data["text"]).strip()
                if text:
                    await asyncio.to_thread(handle_command, text, True)
    except WebSocketDisconnect:
        active_ws.discard(ws)
    except Exception:
        active_ws.discard(ws)


if __name__ == "__main__":
    no_browser = "--no-browser" in sys.argv or os.getenv("NOVA_NO_BROWSER") == "1"
    port = int(os.getenv("PORT", "8000"))
    host = "0.0.0.0" if IS_CLOUD else "127.0.0.1"
    if not no_browser and not IS_CLOUD:
        webbrowser.open(f"http://127.0.0.1:{port}")
    uvicorn.run(app, host=host, port=port)
