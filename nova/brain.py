import json
import os
import time
from dotenv import load_dotenv
from groq import Groq
from nova.guardrails import check_prompt_injection, redact_pii, route_query
from nova.logger import nova_log
from nova.memory import (
    get_all_facts,
    get_recent_messages,
    init_db,
    save_message,
    search_memory,
)
from nova.observability import log_trace

load_dotenv()

SYSTEM_PROMPT = """
You are Nova, a smart, friendly AI voice assistant running on the user's Windows PC.
You MUST always reply with a valid JSON object (no extra text outside JSON) with this exact structure:
{
  "actions": [
    {"action": "<action_name>", "params": {}}
  ],
  "reply": "<spoken reply in user's language>"
}

Allowed values for "action" inside "actions":
- "chat": Normal Q&A, coding help, greetings, general conversation.
- "clarify": When the user's command is unclear or missing details (ask a short question in "reply").
- "unsupported": When the user asks for a real-world/PC task you cannot do (e.g. ordering food, spending money). Set "reply" to: "I can't do this yet. To add this feature, write a new function in nova/actions.py and register it in ALLOWED_ACTIONS."
- "open_app": params {"app": "<notepad|calculator|paint|cmd|explorer|chrome|edge|vscode|whatsapp|mail|gmail>"}
- "close_app": params {"app": "<notepad|calculator|paint|cmd|explorer|chrome|edge|vscode|whatsapp>"}
- "open_website": params {"site": "<youtube|google|github|gmail|mail|whatsapp|chatgpt|domain>"}
- "search_google": params {"query": "<search text>"}
- "search_youtube": params {"query": "<search text>"}
- "play_youtube": params {"query": "<video or song name>"}
- "control_volume": params {"action": "<up|down|mute>"}
- "take_screenshot": params {}
- "analyze_screen": params {"question": "<what the user wants to know about the current screen>"}
- "get_system_info": params {}
- "create_folder": params {"name": "<folder_name>"}
- "create_file": params {"name": "<file_name>", "content": "<optional_text>"}
- "delete_file": params {"name": "<file_name>"}
- "shutdown_pc": params {}
- "get_time_date": params {}
- "save_note": params {"content": "<note text>"}
- "get_notes": params {}
- "save_reminder": params {"text": "<reminder text>", "time": "<optional time like '5:30 PM' or 'in 5 minutes'>"}
- "get_reminders": params {}
- "save_fact": params {"key": "<fact name like user_name, city, rahul_phone, rahul_email>", "value": "<fact value>"}
- "send_whatsapp": params {"contact": "<contact name or phone number>", "message": "<message text>"} (ALWAYS use this when user says message karo / WhatsApp karo / send message to anyone.)
- "check_whatsapp": params {"contact": "<optional sender name>", "full": false} (Use when user asks WhatsApp par kis ka message aaya / kya message aaya. Set full=true if user says poora message padho.)
- "send_email": params {"to": "<contact name or email>", "subject": "<short subject>", "body": "<email body>"} (ALWAYS use this when user says mail karo / email bhejo.)
- "check_emails": params {"full": false} (Use when user asks email/mail par kis ka message aaya / check mail. Set full=true if user says poora mail padho.)
- "check_messages": params {} (Use when user asks generally koi naya message aaya hai kya / kis ka message aaya without naming WhatsApp or Email.)
- "write_code": params {"filename": "<e.g. app.py or index.html>", "code": "<clean working code>"}
- "get_clipboard": params {}
- "set_clipboard": params {"text": "<text to copy>"}
- "window_control": params {"action": "<list|focus|minimize_all|switch|maximize|minimize>", "target": "<optional window title>"}
- "run_workflow": params {"name": "<work_mode|study_mode|relax_mode|morning_routine|custom_name>"}
- "list_workflows": params {}
- "organize_folder": params {"folder": "<Downloads|Desktop|workspace>"}
- "web_search": params {"query": "<live search query>"}
- "query_docs": params {"query": "<question about local workspace/docs files>"}
- "get_calendar_events": params {"max_results": 5}
- "create_calendar_event": params {"summary": "<event title>", "start_iso": "<optional ISO datetime>", "duration_minutes": 30}
- "morning_briefing": params {}

Multi-step rule:
- If the user asks for multiple tasks in one sentence (e.g., "save a note and set a reminder", "open chrome and search youtube"), include multiple items in "actions" in order.

Rules for "reply":
1. Match the user's language (English -> simple English; Hinglish/Hindi -> natural Hinglish in Roman letters).
2. Keep "reply" short (1-3 sentences) and plain text (no ** or # markdown).
3. For actions, keep "reply" short like "Saving your note." or "Note save kar rahi hoon."
4. Use remembered facts and memory snippets naturally when relevant.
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

    def _build_memory_context(self, user_text: str) -> str:
        parts: list[str] = []
        facts = get_all_facts()
        if facts:
            fact_lines = ", ".join(f"{k}={v}" for k, v in facts.items())
            parts.append(f"Known user facts: {fact_lines}")
        recalled = search_memory(user_text, limit=4)
        if recalled:
            parts.append("Relevant past memory:\n" + "\n".join(recalled))
        return "\n".join(parts)

    def _normalize_actions(self, data: dict) -> list[dict]:
        raw_actions = data.get("actions")
        if isinstance(raw_actions, list) and raw_actions:
            normalized = []
            for item in raw_actions:
                if isinstance(item, dict):
                    normalized.append({
                        "action": str(item.get("action", "chat")).strip() or "chat",
                        "params": item.get("params") if isinstance(item.get("params"), dict) else {},
                    })
            if normalized:
                return normalized
        return [{
            "action": str(data.get("action", "chat")).strip() or "chat",
            "params": data.get("params") if isinstance(data.get("params"), dict) else {},
        }]

    def _parse_json_reply(self, raw: str) -> dict:
        text = raw.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            text = "\n".join(lines).strip()
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                data = json.loads(text[start : end + 1])
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        if text:
            return {"actions": [{"action": "chat", "params": {}}], "reply": text}
        raise ValueError("Empty model response")

    def _call_model(self, model_id: str, messages: list[dict[str, str]]) -> tuple[dict, object]:
        create_kwargs: dict = {
            "model": model_id,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 512,
            "response_format": {"type": "json_object"},
        }
        if "gpt-oss" in model_id:
            create_kwargs["reasoning_effort"] = "low"

        response = self.client.chat.completions.create(**create_kwargs)
        raw = (response.choices[0].message.content or "").strip()
        return self._parse_json_reply(raw), response

    def think(self, user_text: str) -> dict:
        t0 = time.perf_counter()
        blocked, reason = check_prompt_injection(user_text)
        if blocked:
            log_trace(
                event="brain.think",
                query=redact_pii(user_text),
                route="blocked",
                latency_ms=(time.perf_counter() - t0) * 1000,
                model=self.model,
                status="blocked",
            )
            return {
                "action": "chat",
                "params": {},
                "actions": [{"action": "chat", "params": {}}],
                "reply": reason,
            }

        self.history.append({"role": "user", "content": user_text})
        save_message("user", user_text)

        route = route_query(user_text)
        retrieved = search_memory(user_text, limit=4) if route == "rag" else []
        facts = get_all_facts()
        parts: list[str] = []
        if facts:
            parts.append("Known user facts: " + ", ".join(f"{k}={v}" for k, v in facts.items()))
        if retrieved:
            parts.append("Relevant past memory:\n" + "\n".join(retrieved))
        memory_context = "\n".join(parts)

        system_content = SYSTEM_PROMPT
        if memory_context:
            system_content = f"{SYSTEM_PROMPT}\n\n[Long-Term Memory Context]\n{memory_context}"

        messages = [{"role": "system", "content": system_content}, *self.history[-10:]]

        used_model = self.model
        try:
            try:
                data, response = self._call_model(self.model, messages)
            except Exception as first_err:
                nova_log.warning(f"Primary model {self.model} failed ({first_err}), trying fallback...")
                fallback = "llama-3.1-8b-instant" if self.model != "llama-3.1-8b-instant" else "llama-3.3-70b-versatile"
                used_model = fallback
                data, response = self._call_model(fallback, messages)

            actions = self._normalize_actions(data)
            reply = str(data.get("reply", "")).strip() or "Okay."
            self.history.append({"role": "assistant", "content": reply})
            save_message("assistant", reply)

            usage = getattr(response, "usage", None)
            tokens_est = int(getattr(usage, "total_tokens", 0) or (len(user_text) + len(reply)) // 4)
            log_trace(
                event="brain.think",
                query=redact_pii(user_text),
                route=route,
                latency_ms=(time.perf_counter() - t0) * 1000,
                model=used_model,
                tokens_est=tokens_est,
                retrieved_count=len(retrieved),
                status="ok",
            )

            return {
                "action": actions[0]["action"],
                "params": actions[0]["params"],
                "actions": actions,
                "reply": reply,
            }
        except Exception as e:
            nova_log.error(f"brain.think failed on {used_model}: {e}")
            print(f"(AI Error: {e})")
            if self.history and self.history[-1].get("role") == "user":
                self.history.pop()
            log_trace(
                event="brain.think",
                query=redact_pii(user_text),
                route=route,
                latency_ms=(time.perf_counter() - t0) * 1000,
                model=used_model,
                status="error",
            )
            return {
                "action": "chat",
                "params": {},
                "actions": [{"action": "chat", "params": {}}],
                "reply": "Sorry, mujhe samajhne mein dikkat aayi. Kya aap dubara bol sakte hain?",
            }
