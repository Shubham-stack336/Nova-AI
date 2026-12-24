import json
import os
from dotenv import load_dotenv
from groq import Groq
from nova.memory import get_recent_messages, init_db, save_message

load_dotenv()

SYSTEM_PROMPT = """
You are Nova, a friendly AI voice assistant running on the user's Windows PC.
You MUST always reply with a valid JSON object (no extra text outside JSON) with this exact structure:
{
  "action": "<action_name>",
  "params": {},
  "reply": "<spoken reply in user's language>"
}

Allowed values for "action":
- "chat": Normal Q&A, coding help, greetings, general conversation.
- "clarify": When the user's command is unclear or missing details (ask a short question in "reply").
- "unsupported": When the user asks for a real-world/PC task you cannot do (e.g. sending WhatsApp/emails, ordering food, spending money). Set "reply" to: "I can't do this yet. To add this feature, write a new function in nova/actions.py and register it in ALLOWED_ACTIONS."
- "open_app": params {"app": "<notepad|calculator|paint|cmd|explorer|chrome|edge|vscode>"}
- "close_app": params {"app": "<notepad|calculator|paint|cmd|explorer|chrome|edge|vscode>"}
- "open_website": params {"site": "<youtube|google|github|gmail|chatgpt|domain>"}
- "search_google": params {"query": "<search text>"}
- - "search_youtube": params {"query": "<search text>"} (Use when user says search on YouTube / YouTube par search karo / YouTube par dikhao.)
- "play_youtube": params {"query": "<video or song name>"} (Use when user says play on YouTube / YouTube par chalao / YouTube par first episode ya video lagao.)
- "control_volume": params {"action": "<up|down|mute>"}
- "take_screenshot": params {}
- "create_folder": params {"name": "<folder_name>"}
- "create_file": params {"name": "<file_name>", "content": "<optional_text>"}
- "delete_file": params {"name": "<file_name>"}
- "shutdown_pc": params {}
- "get_time_date": params {}
- "save_note": params {"content": "<note text>"}
- "get_notes": params {}
- "save_reminder": params {"text": "<reminder text>", "time": "<optional time>"}
- "get_reminders": params {}

Rules for "reply":
1. Match the user's language (English -> simple English; Hinglish/Hindi -> natural Hinglish in Roman letters).
2. Keep "reply" short (1-3 sentences) and plain text (no ** or # markdown).
3. For actions, keep "reply" short like "Saving your note." or "Note save kar rahi hoon."
- "write_code": params {"filename": "<e.g. app.py or index.html>", "code": "<clean working code>"} (Keep "reply" as a short 1-2 line voice summary of what the code does.)
""".strip()


class NovaBrain:
    def __init__(self) -> None:
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise ValueError(
                "GROQ_API_KEY not found! Please create a .env file and add GROQ_API_KEY=your_key"
            )
        init_db()
        self.client = Groq(api_key=api_key)
        self.model = self._pick_model()
        print(f"(Using Groq model: {self.model})")
        # Startup par SQLite se pichli 10 baatein load karo
        self.history: list[dict[str, str]] = get_recent_messages(limit=10)

    def _pick_model(self) -> str:
        preferred = (
            "llama-3.1-8b-instant",
            "llama-3.3-70b-versatile",
            "openai/gpt-oss-20b",
            "qwen/qwen3-32b",
            "gemma2-9b-it",
        )
        try:
            available = {m.id for m in self.client.models.list().data}
            for model_id in preferred:
                if model_id in available:
                    return model_id
            for model_id in sorted(available):
                if "whisper" not in model_id and "guard" not in model_id and "tts" not in model_id:
                    return model_id
        except Exception:
            pass
        return "llama-3.1-8b-instant"

    def think(self, user_text: str) -> dict:
        self.history.append({"role": "user", "content": user_text})
        save_message("user", user_text)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, *self.history[-10:]]

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            raw = (response.choices[0].message.content or "").strip()
            data = json.loads(raw)

            reply = str(data.get("reply", "")).strip() or "Okay."
            self.history.append({"role": "assistant", "content": reply})
            save_message("assistant", reply)

            return {
                "action": str(data.get("action", "chat")).strip(),
                "params": data.get("params") if isinstance(data.get("params"), dict) else {},
                "reply": reply,
            }
        except Exception as e:
            print(f"(AI Error: {e})")
            return {
                "action": "chat",
                "params": {},
                "reply": "Sorry, mujhe samajhne mein dikkat aayi. Kya aap dubara bol sakte hain?",
            }