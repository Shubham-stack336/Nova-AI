from contextlib import asynccontextmanager
import os
import threading
import webbrowser
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel
import uvicorn

from nova.actions import RISKY_ACTIONS, execute_action
from nova.brain import NovaBrain
from nova.memory import get_recent_messages, list_notes, list_reminders
from nova.voice import listen, speak

WAKE_WORDS = ("hello nova", "hello nov", "halo nova", "hlo nova", "hey nova")
SLEEP_WORDS = ("nova stop", "stop listening")
EXIT_WORDS = ("nova exit", "nova quit", "exit nova")
CONFIRM_WORDS = ("yes", "yeah", "haan", "ha", "confirm", "kar do", "sure", "ok")
SPEAK_RESULT_ACTIONS = {
    "get_time_date",
    "take_screenshot",
    "save_note",
    "get_notes",
    "save_reminder",
    "get_reminders",
    "write_code",
    "play_youtube"
}


# Shared state jo React UI aur Voice thread dono use karenge
state = {
    "status": "starting",
    "is_awake": False,
}
brain: NovaBrain | None = None


def extract_wake_command(text: str) -> tuple[bool, str]:
    lowered = text.lower().strip()
    for wake in WAKE_WORDS:
        if wake in lowered:
            after_wake = lowered.split(wake, 1)[1].strip(" ,.!?")
            return True, after_wake
    return False, ""


def ask_confirmation(action: str, params: dict) -> bool:
    target = params.get("name", "this item") if action == "delete_file" else "your PC"
    state["status"] = "speaking"
    speak(f"Warning: Are you sure you want to {action.replace('_', ' ')} {target}? Say yes to confirm.")
    state["status"] = "listening"
    answer = listen(prompt="Waiting for confirmation (yes/no)...")
    return any(word in answer.lower().strip() for word in CONFIRM_WORDS)


def handle_command(command: str) -> str:
    """Process a command via NovaBrain and execute allowed actions safely."""
    assert brain is not None
    decision = brain.think(command)
    action = decision["action"]
    params = decision["params"]
    reply = decision["reply"]

    if action in ("chat", "clarify", "unsupported"):
        state["status"] = "speaking"
        speak(reply)
        return reply

    if action in RISKY_ACTIONS:
        if ask_confirmation(action, params):
            result = execute_action(action, params)
            state["status"] = "speaking"
            speak(result)
            return result
        state["status"] = "speaking"
        speak("Okay, action cancelled.")
        return "Okay, action cancelled."

    if action not in SPEAK_RESULT_ACTIONS:
        state["status"] = "speaking"
        speak(reply)

    result = execute_action(action, params)
    print(f"Action Result: {result}")
    if action in SPEAK_RESULT_ACTIONS:
        state["status"] = "speaking"
        speak(result)
        return result
    return reply


def voice_loop() -> None:
    """Background thread that runs Nova's mic loop."""
    state["status"] = "speaking"
    speak("Nova is ready. Say Hello Nova to wake me up.")

    while True:
        try:
            if not state["is_awake"]:
                state["status"] = "sleeping"
                text = listen(prompt="Sleeping... (Say 'Hello Nova')", silent_errors=True)
                if not text:
                    continue
                woke, command = extract_wake_command(text)
                if not woke:
                    continue
                state["is_awake"] = True
                if not command:
                    state["status"] = "speaking"
                    speak("Yes, I am listening.")
                    continue
            else:
                state["status"] = "listening"
                command = listen(prompt="Listening...")
                if not command:
                    continue

            lowered = command.lower().strip()
            if any(word in lowered for word in EXIT_WORDS):
                state["status"] = "speaking"
                speak("Goodbye! Shutting down Nova.")
                os._exit(0)

            if any(word in lowered for word in SLEEP_WORDS):
                state["is_awake"] = False
                state["status"] = "speaking"
                speak("Okay, going to sleep. Say Hello Nova when you need me.")
                continue

            handle_command(command)
        except Exception as e:
            print(f"(Voice Loop Error: {e})")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global brain
    brain = NovaBrain()
    thread = threading.Thread(target=voice_loop, daemon=True)
    thread.start()
    yield


app = FastAPI(title="Nova AI Assistant", lifespan=lifespan)


class CommandRequest(BaseModel):
    text: str


@app.get("/")
def serve_ui():
    return FileResponse("frontend/index.html")


@app.get("/api/status")
def get_status():
    return {
        "status": state["status"],
        "is_awake": state["is_awake"],
        "messages": get_recent_messages(limit=20),
        "notes": list_notes(limit=10),
        "reminders": [
            {"text": t, "time": tm} for t, tm in list_reminders(limit=10)
        ],
    }


@app.post("/api/command")
def send_command(req: CommandRequest):
    text = req.text.strip()
    if not text:
        return {"reply": ""}
    reply = handle_command(text)
    return {"reply": reply}


@app.post("/api/toggle-sleep")
def toggle_sleep():
    state["is_awake"] = not state["is_awake"]
    state["status"] = "listening" if state["is_awake"] else "sleeping"
    return {"is_awake": state["is_awake"], "status": state["status"]}


if __name__ == "__main__":
    webbrowser.open("http://127.0.0.1:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000)