"""Multi-user Cloud API + Companion Device Relay for Nova AI."""
import asyncio
import base64
from datetime import datetime
import os
import uuid
import edge_tts
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

from nova.auth import (
    authenticate_user,
    claim_pairing_code,
    create_pairing_code,
    list_user_devices,
    register_user,
    touch_device,
    verify_device_token,
    verify_session_token,
)
from nova.brain import NovaBrain
from nova.knowledge import extract_uploaded_text, web_search
from nova.memory import (
    add_note,
    add_reminder,
    delete_fact,
    get_all_facts,
    get_due_reminders,
    get_recent_messages,
    init_db,
    list_notes,
    list_reminders,
    mark_reminder_triggered,
    save_fact,
)
from nova.observability import get_metrics_summary
from nova.permissions import get_permissions, is_action_allowed, set_permissions
from nova.study import add_study_task, generate_quiz, get_study_plan, log_study_progress
from nova.workflows import load_workflows, save_workflow

VOICE = "en-IN-NeerjaExpressiveNeural"

app = FastAPI(title="Nova AI Cloud API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_db()
brains_by_user: dict[str, NovaBrain] = {}
companion_sockets: dict[str, WebSocket] = {}
pending_device_calls: dict[str, asyncio.Future] = {}
pending_confirmations: dict[str, dict] = {}
action_logs_by_user: dict[str, list[dict]] = {}
CLOUD_RISKY_ACTIONS = {"delete_file", "shutdown_pc", "send_email", "send_whatsapp", "organize_folder"}


def _log_user_action(user_id: str, action: str, status: str, detail: str) -> None:
    entries = action_logs_by_user.setdefault(user_id, [])
    entries.append({
        "time": datetime.now().strftime("%H:%M:%S"),
        "action": action,
        "status": status,
        "detail": str(detail)[:200],
    })
    if len(entries) > 50:
        del entries[:-50]


def get_brain(user_id: str) -> NovaBrain:
    uid = user_id or "default"
    if uid not in brains_by_user:
        brains_by_user[uid] = NovaBrain(user_id=uid)
    return brains_by_user[uid]


def _require_user(authorization: str | None) -> dict:
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    user = verify_session_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Login required. Please sign in first.")
    return user


async def synthesize_base64(text: str) -> str:
    """Generate MP3 audio in memory with edge-tts and return base64."""
    if not text:
        return ""
    try:
        communicate = edge_tts.Communicate(text, VOICE, rate="+12%")
        chunks = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        return base64.b64encode(b"".join(chunks)).decode("ascii")
    except Exception as e:
        print(f"(Cloud TTS Error: {e})")
        return ""


async def dispatch_to_companion(user_id: str, action: str, params: dict, timeout: float = 25.0) -> str:
    ws = companion_sockets.get(user_id)
    if ws is None:
        return (
            "Aapka laptop abhi paired/online nahi hai. Top bar mein 'Pair My Laptop' par click karke "
            "companion agent connect karein."
        )
    req_id = uuid.uuid4().hex
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()
    pending_device_calls[req_id] = fut
    try:
        await ws.send_json({"type": "exec", "request_id": req_id, "action": action, "params": params})
        res = await asyncio.wait_for(fut, timeout=timeout)
        return str(res)
    except asyncio.TimeoutError:
        return "Laptop companion ne time par respond nahi kiya."
    except Exception as e:
        companion_sockets.pop(user_id, None)
        return f"Laptop companion connection error: {e}"
    finally:
        pending_device_calls.pop(req_id, None)


async def run_cloud_action(user_id: str, action: str, params: dict, reply: str) -> str:
    """Handle cloud-safe actions or relay desktop actions to the user's own paired laptop."""
    if action in ("chat", "clarify", "unsupported"):
        return reply

    if action == "get_time_date":
        return datetime.now().strftime("Abhi time %I:%M %p hai, aur aaj ki date %d %B %Y hai.")

    if action == "save_note":
        content = str(params.get("content", "")).strip()
        if not content:
            return "Note mein kya save karna hai?"
        add_note(content, user_id=user_id)
        return f"Note save kar diya hai: {content}"

    if action == "get_notes":
        notes = list_notes(limit=10, user_id=user_id)
        if not notes:
            return "Abhi koi notes saved nahi hain."
        return "Aapke recent notes hain: " + ". ".join(f"{i + 1}: {n}" for i, n in enumerate(notes))

    if action == "save_reminder":
        text = str(params.get("text", "")).strip()
        r_time = str(params.get("time", "")).strip()
        if not text:
            return "Kis cheez ka reminder lagana hai?"
        add_reminder(text, r_time, user_id=user_id)
        return f"Reminder save kar diya hai: {text}" + (f" ({r_time})" if r_time else "")

    if action == "get_reminders":
        reminders = list_reminders(limit=10, user_id=user_id)
        if not reminders:
            return "Abhi koi reminders saved nahi hain."
        items = [f"{i + 1}: {t}" + (f" ({tm})" if tm else "") for i, (t, tm) in enumerate(reminders)]
        return "Aapke reminders hain: " + ". ".join(items)

    if action == "save_fact":
        k = str(params.get("key", "")).strip()
        v = str(params.get("value", "")).strip()
        if not k or not v:
            return "Fact save karne ke liye key aur value batayein."
        save_fact(k, v, user_id=user_id)
        return f"Fact save ho gaya: {k} = {v}"

    if action == "web_search":
        return web_search(str(params.get("query", "")))

    if action == "add_study_task":
        return add_study_task(
            str(params.get("title", "")),
            str(params.get("schedule", "")),
            str(params.get("kind", "dsa")),
            user_id=user_id,
        )

    if action == "get_study_plan":
        return get_study_plan(user_id=user_id)

    if action == "generate_quiz":
        return generate_quiz(str(params.get("topic", "")))

    if action == "log_study_progress":
        return log_study_progress(str(params.get("title_or_topic", "")), user_id=user_id)

    return await dispatch_to_companion(user_id, action, params)


class AuthRequest(BaseModel):
    username: str
    password: str


class PairClaimRequest(BaseModel):
    code: str
    device_name: str = "My Laptop"
    os_name: str = ""


class CommandRequest(BaseModel):
    text: str


class FactRequest(BaseModel):
    key: str
    value: str


class CloudConfirmRequest(BaseModel):
    confirm_id: str = ""
    approved: bool = False


class WorkflowCreateRequest(BaseModel):
    name: str
    apps: str = ""
    steps: list[dict] = []


class PermissionsRequest(BaseModel):
    permissions: dict[str, bool]


@app.get("/")
def health():
    return {"status": "ok", "service": "Nova AI Cloud API"}


@app.get("/api/ping")
def ping_cloud():
    return {"ok": True, "service": "nova-cloud", "ts": int(datetime.now().timestamp())}


@app.post("/api/auth/register")
def api_register(req: AuthRequest):
    ok, data = register_user(req.username, req.password)
    if not ok:
        raise HTTPException(status_code=400, detail=str(data))
    return data


@app.post("/api/auth/login")
def api_login(req: AuthRequest):
    ok, data = authenticate_user(req.username, req.password)
    if not ok:
        raise HTTPException(status_code=401, detail=str(data))
    return data


@app.get("/api/auth/me")
def api_me(authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    return {
        "user_id": user["user_id"],
        "username": user["username"],
        "companion_online": user["user_id"] in companion_sockets,
    }


@app.post("/api/pair/create")
def api_pair_create(authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    return create_pairing_code(user["user_id"])


@app.post("/api/pair/claim")
def api_pair_claim(req: PairClaimRequest):
    ok, data = claim_pairing_code(req.code, req.device_name, req.os_name)
    if not ok:
        raise HTTPException(status_code=400, detail=str(data))
    return data


@app.get("/api/devices")
def api_devices(authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    uid = user["user_id"]
    return {
        "companion_online": uid in companion_sockets,
        "devices": list_user_devices(uid),
    }


@app.get("/api/status")
def get_status(authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    uid = user["user_id"]
    last_err = getattr(brains_by_user.get(uid), "last_error", "")
    due_items = get_due_reminders(user_id=uid)
    for item in due_items:
        mark_reminder_triggered(int(item["id"]))
    return {
        "status": "cloud",
        "is_awake": True,
        "user_id": uid,
        "username": user["username"],
        "companion_online": uid in companion_sockets,
        "last_error": last_err,
        "due_reminders": [item["text"] for item in due_items],
        "messages": get_recent_messages(limit=20, user_id=uid),
        "notes": list_notes(limit=10, user_id=uid),
        "reminders": [{"text": t, "time": tm} for t, tm in list_reminders(limit=10, user_id=uid)],
    }


@app.get("/api/metrics")
def get_metrics(authorization: str | None = Header(default=None)):
    _require_user(authorization)
    return get_metrics_summary()


@app.get("/api/memory")
def get_memory(authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    uid = user["user_id"]
    return {
        "facts": get_all_facts(user_id=uid),
        "notes": list_notes(limit=20, user_id=uid),
        "reminders": [{"text": t, "time": tm} for t, tm in list_reminders(limit=20, user_id=uid)],
        "workflows": sorted(load_workflows().keys()),
    }


@app.post("/api/workflows")
def api_create_workflow(req: WorkflowCreateRequest, authorization: str | None = Header(default=None)):
    _require_user(authorization)
    steps = list(req.steps)
    if not steps and req.apps.strip():
        for raw in req.apps.split(","):
            item = raw.strip()
            if item:
                steps.append({"action": "open_app", "params": {"app": item.lower()}})
    msg = save_workflow(req.name, steps)
    return {"ok": True, "message": msg, "workflows": sorted(load_workflows().keys())}


@app.post("/api/memory/fact")
def api_save_fact(req: FactRequest, authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    uid = user["user_id"]
    save_fact(req.key, req.value, user_id=uid)
    return {"ok": True, "facts": get_all_facts(user_id=uid)}


@app.delete("/api/memory/fact/{key}")
def api_delete_fact(key: str, authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    uid = user["user_id"]
    delete_fact(key, user_id=uid)
    return {"ok": True, "facts": get_all_facts(user_id=uid)}


@app.get("/api/permissions")
def api_get_permissions(authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    return {"permissions": get_permissions(user["user_id"])}


@app.post("/api/permissions")
def api_set_permissions(req: PermissionsRequest, authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    return {"permissions": set_permissions(req.permissions, user["user_id"])}


@app.get("/api/action-log")
def get_action_log(authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    return {"logs": list(reversed(action_logs_by_user.get(user["user_id"], [])))}


@app.post("/api/confirm")
async def cloud_confirm(req: CloudConfirmRequest, authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    uid = user["user_id"]
    pending = pending_confirmations.pop(req.confirm_id, None)
    if not pending or pending.get("user_id") != uid:
        return {"ok": False, "reply": "No matching pending action."}
    if not req.approved:
        _log_user_action(uid, pending["action"], "cancelled", "User cancelled action")
        return {"ok": True, "reply": "Action cancelled."}
    out = await run_cloud_action(uid, pending["action"], pending["params"], "")
    _log_user_action(uid, pending["action"], "executed", out)
    audio_b64 = await synthesize_base64(out)
    return {"ok": True, "reply": out, "audio_base64": audio_b64}


@app.post("/api/command")
async def send_command(req: CommandRequest, authorization: str | None = Header(default=None)):
    user = _require_user(authorization)
    uid = user["user_id"]
    text = req.text.strip()
    if not text:
        return {"reply": "", "audio_base64": ""}

    decision = get_brain(uid).think(text)
    actions = decision.get("actions") or [{"action": decision["action"], "params": decision["params"]}]
    results = []
    for item in actions:
        act = item.get("action", "chat")
        params = item.get("params") or {}
        allowed, reason = is_action_allowed(act, uid)
        if not allowed:
            _log_user_action(uid, act, "blocked_by_permission", reason)
            results.append(reason)
            continue
        if act in CLOUD_RISKY_ACTIONS or "buy" in act.lower():
            cid = uuid.uuid4().hex[:12]
            pending_confirmations[cid] = {"user_id": uid, "action": act, "params": params}
            prompt = f"Confirm action '{act.replace('_', ' ')}' with {params}?"
            _log_user_action(uid, act, "awaiting_confirmation", prompt)
            audio_b64 = await synthesize_base64("Please confirm this action on screen.")
            return {
                "reply": prompt,
                "audio_base64": audio_b64,
                "confirm_required": True,
                "confirm_id": cid,
                "action": act,
                "params": params,
            }
        out = await run_cloud_action(uid, act, params, decision["reply"])
        _log_user_action(uid, act, "ok", out)
        if out:
            results.append(out)
    reply = " ".join(results).strip() or decision["reply"]
    audio_b64 = await synthesize_base64(reply)
    return {"reply": reply, "audio_base64": audio_b64}


@app.post("/api/docs/summarize")
async def summarize_uploaded_doc(
    file: UploadFile = File(...),
    question: str = Form(default="Summarize this document in 3-5 clear bullet points."),
    authorization: str | None = Header(default=None),
):
    user = _require_user(authorization)
    uid = user["user_id"]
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
    decision = get_brain(uid).think(prompt)
    reply = decision.get("reply") or "Summary ready."
    _log_user_action(uid, "summarize_doc", "ok", f"{file.filename}: {reply[:120]}")
    audio_b64 = await synthesize_base64(reply)
    return {"reply": reply, "audio_base64": audio_b64, "filename": file.filename}


@app.websocket("/ws/companion")
async def companion_ws(ws: WebSocket, device_id: str = "", device_token: str = ""):
    device = verify_device_token(device_id, device_token)
    if not device:
        await ws.close(code=4001)
        return
    uid = device["user_id"]
    await ws.accept()
    companion_sockets[uid] = ws
    touch_device(device_id)
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "ping":
                touch_device(device_id)
                await ws.send_json({"type": "pong"})
            elif msg.get("type") == "result":
                req_id = msg.get("request_id", "")
                fut = pending_device_calls.get(req_id)
                if fut and not fut.done():
                    fut.set_result(msg.get("result", "Done."))
    except WebSocketDisconnect:
        if companion_sockets.get(uid) is ws:
            companion_sockets.pop(uid, None)
    except Exception:
        if companion_sockets.get(uid) is ws:
            companion_sockets.pop(uid, None)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
