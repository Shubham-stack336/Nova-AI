import base64
from datetime import datetime
import os
import edge_tts
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

from nova.brain import NovaBrain
from nova.memory import (
    add_note,
    add_reminder,
    get_recent_messages,
    list_notes,
    list_reminders,
)

VOICE = "en-IN-NeerjaExpressiveNeural"

app = FastAPI(title="Nova AI Cloud API")

# Allow Vercel frontend (and local testing) to call this Render API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

brain: NovaBrain | None = None


def get_brain() -> NovaBrain:
    global brain
    if brain is None:
        brain = NovaBrain()
    return brain


async def synthesize_base64(text: str) -> str:
    """Generate MP3 audio in memory with edge-tts and return base64."""
    try:
        communicate = edge_tts.Communicate(text, VOICE, rate="+12%")
        chunks = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        audio_bytes = b"".join(chunks)
        return base64.b64encode(audio_bytes).decode("ascii")
    except Exception as e:
        print(f"(Cloud TTS Error: {e})")
        return ""


def run_cloud_action(action: str, params: dict, reply: str) -> str:
    """Handle cloud-safe actions (notes, reminders, time/date, chat)."""
    if action in ("chat", "clarify", "unsupported"):
        return reply

    if action == "get_time_date":
        return datetime.now().strftime("Abhi time %I:%M %p hai, aur aaj ki date %d %B %Y hai.")

    if action == "save_note":
        content = str(params.get("content", "")).strip()
        if not content:
            return "Note mein kya save karna hai?"
        add_note(content)
        return f"Note save kar diya hai: {content}"

    if action == "get_notes":
        notes = list_notes()
        if not notes:
            return "Abhi koi notes saved nahi hain."
        return "Aapke recent notes hain: " + ". ".join(
            f"{i + 1}: {n}" for i, n in enumerate(notes)
        )

    if action == "save_reminder":
        text = str(params.get("text", "")).strip()
        r_time = str(params.get("time", "")).strip()
        if not text:
            return "Kis cheez ka reminder lagana hai?"
        add_reminder(text, r_time)
        return f"Reminder save kar diya hai: {text}" + (f" ({r_time})" if r_time else "")

    if action == "get_reminders":
        reminders = list_reminders()
        if not reminders:
            return "Abhi koi reminders saved nahi hain."
        items = [
            f"{i + 1}: {t}" + (f" ({tm})" if tm else "")
            for i, (t, tm) in enumerate(reminders)
        ]
        return "Aapke reminders hain: " + ". ".join(items)

    return "Yeh PC action sirf local desktop mode mein chalta hai. Cloud mode mein aap chat, notes, reminders, aur time/date use kar sakte hain."


class CommandRequest(BaseModel):
    text: str


@app.get("/")
def health():
    return {"status": "ok", "service": "Nova AI Cloud API"}


@app.get("/api/status")
def get_status():
    last_err = getattr(brain, "last_error", "") if brain is not None else ""
    return {
        "status": "cloud",
        "is_awake": True,
        "last_error": last_err,
        "messages": get_recent_messages(limit=20),
        "notes": list_notes(limit=10),
        "reminders": [{"text": t, "time": tm} for t, tm in list_reminders(limit=10)],
    }


@app.post("/api/command")
async def send_command(req: CommandRequest):
    text = req.text.strip()
    if not text:
        return {"reply": "", "audio_base64": ""}

    decision = get_brain().think(text)
    reply = run_cloud_action(decision["action"], decision["params"], decision["reply"])
    audio_b64 = await synthesize_base64(reply)
    return {"reply": reply, "audio_base64": audio_b64}


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
