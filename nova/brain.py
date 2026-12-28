import json
import os
import re
import time
from dotenv import load_dotenv
from groq import Groq
from nova.guardrails import check_prompt_injection, redact_pii, route_query
from nova.logger import log_event, nova_log
from nova.memory import (
    get_all_facts,
    get_recent_messages,
    init_db,
    save_message,
    search_memory,
)
from nova.observability import log_trace
from nova.plugins import get_tool_schemas

load_dotenv()

# Clean prompt for NATIVE tool calling (NO JSON-schema instruction to avoid fake "json" tool calls)
TOOL_SYSTEM_PROMPT = """
You are Nova, a fast, reliable, Jarvis-like AI voice assistant running on the user's Windows PC.
The user speaks in English, Hinglish (Roman Hindi), or Hindi (Devanagari). Always understand all three.

Rules:
1. When the user wants an action on the PC (open/close app, volume, screenshot, notes, reminders, WhatsApp, email, search, files, workflows, calendar, etc.), call the appropriate tool directly using its exact parameters.
2. NEVER call a tool named "json" or "JSON". NEVER wrap arguments inside a "params" key.
3. For multi-step requests (e.g. "open chrome and search youtube", "save a note and set a reminder"), call multiple tools in order.
4. For normal Q&A, coding help, greetings, or general chat, reply directly in plain text without calling any tool.
5. Resolve references like "it", "isko", "him", "usse", "that" using [Recent Action Context] and conversation history.
6. If the action, target, or contact is ambiguous or missing critical details, do NOT guess — ask ONE short clarifying question.
7. If the user corrects you or teaches a nickname/preference (e.g. "Rahul ko bhai yaad rakhna" or "my city is Jaipur"), call `save_fact` to remember it.
8. Reply rules: match the user's language (English -> simple English; Hinglish/Hindi -> natural Hinglish in Roman letters). Keep replies short (1-2 sentences), plain text (no ** or # markdown).
""".strip()

# Fallback prompt ONLY for JSON-mode calls when native tool calling is unavailable
JSON_SYSTEM_PROMPT = """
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
- "clarify": When the user's command is unclear or missing details (ask ONE short question in "reply").
- "unsupported": When the user asks for a real-world/PC task you cannot do (e.g. ordering food, spending money).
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
- "lock_pc": params {}
- "get_time_date": params {}
- "save_note": params {"content": "<note text>"}
- "get_notes": params {}
- "save_reminder": params {"text": "<reminder text>", "time": "<optional time>"}
- "get_reminders": params {}
- "save_fact": params {"key": "<fact name>", "value": "<fact value>"}
- "send_whatsapp": params {"contact": "<contact name or phone>", "message": "<message text>"}
- "check_whatsapp": params {"contact": "<optional sender name>", "full": false}
- "send_email": params {"to": "<contact name or email>", "subject": "<subject>", "body": "<email body>"}
- "check_emails": params {"limit": 5, "full": false}
- "check_messages": params {}
- "write_code": params {"filename": "<file>", "code": "<code>"}
- "get_clipboard": params {}
- "set_clipboard": params {"text": "<text>"}
- "window_control": params {"action": "<list|focus|minimize_all|switch|maximize|minimize>", "target": "<optional>"}
- "run_workflow": params {"name": "<work_mode|study_mode|relax_mode|morning_routine|custom_name>"}
- "list_workflows": params {}
- "organize_folder": params {"folder": "<Downloads|Desktop|workspace>"}
- "web_search": params {"query": "<query>"}
- "query_docs": params {"query": "<query>"}
- "find_file": params {"query": "<query>"}
- "open_file": params {"name": "<name>"}
- "get_calendar_events": params {"max_results": 5}
- "create_calendar_event": params {"summary": "<title>", "start_iso": "<optional>", "duration_minutes": 30}
- "morning_briefing": params {}

Rules for "reply":
1. Match the user's language (English -> simple English; Hinglish/Hindi -> natural Hinglish in Roman letters).
2. Keep "reply" short (1-2 sentences) and plain text (no ** or # markdown).
3. Use [Recent Action Context] and remembered facts to resolve "it", "him", "that", "isko", "usse".
4. If ambiguous, return action "clarify" with ONE short question.
""".strip()

# Keep alias for backwards compatibility with any external imports
SYSTEM_PROMPT = JSON_SYSTEM_PROMPT

_APP_ALIASES: dict[str, str] = {
    "notepad": "notepad",
    "नोटपैड": "notepad",
    "calculator": "calculator",
    "calc": "calculator",
    "कैलकुलेटर": "calculator",
    "paint": "paint",
    "पेंट": "paint",
    "cmd": "cmd",
    "terminal": "cmd",
    "command prompt": "cmd",
    "explorer": "explorer",
    "file explorer": "explorer",
    "files": "explorer",
    "chrome": "chrome",
    "google chrome": "chrome",
    "क्रोम": "chrome",
    "edge": "edge",
    "vscode": "vscode",
    "vs code": "vscode",
    "code": "vscode",
    "whatsapp": "whatsapp",
    "व्हाट्सएप": "whatsapp",
    "व्हाट्सऐप": "whatsapp",
    "gmail": "gmail",
    "mail": "mail",
}

_MULTI_STEP_MARKERS = (" and ", " aur ", " और ", " phir ", " फिर ", " then ", ",")
_PRONOUN_MARKERS = (" it", " that", " this", " him", " her", " them", " isko", " isse", " usko", " usse", " इसको", " उसको")


class NovaBrain:
    def __init__(self, user_id: str = "default") -> None:
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise ValueError(
                "GROQ_API_KEY not found! Please create a .env file and add GROQ_API_KEY=your_key"
            )
        init_db()
        self.user_id = user_id or "default"
        self.client = Groq(api_key=api_key)
        self.fallback_models: list[str] = []
        self.model = self._pick_model()
        self.last_error: str = ""
        self.context: dict[str, str] = {}
        print(f"(Using Groq model: {self.model})")
        try:
            self.history: list[dict[str, str]] = get_recent_messages(limit=10, user_id=self.user_id)
        except Exception as e:
            nova_log.warning(f"Failed to load history: {e}")
            self.history = []

    def record_action_outcome(self, action: str, params: dict, result: str) -> None:
        """Store structured working context so follow-ups ('open it', 'send him that') work."""
        self.context["last_action"] = action
        self.context["last_result"] = str(result)[:200]
        if isinstance(params, dict):
            if params.get("app"):
                self.context["last_app"] = str(params["app"])
            if params.get("name"):
                self.context["last_file"] = str(params["name"])
            if params.get("filename"):
                self.context["last_file"] = str(params["filename"])
            if params.get("contact"):
                self.context["last_contact"] = str(params["contact"])
            if params.get("to"):
                self.context["last_contact"] = str(params["to"])
            if params.get("message"):
                self.context["last_message"] = str(params["message"])[:200]
            if params.get("body"):
                self.context["last_message"] = str(params["body"])[:200]
            if params.get("query"):
                self.context["last_query"] = str(params["query"])[:200]
            if params.get("site"):
                self.context["last_site"] = str(params["site"])

    def _pick_model(self) -> str:
        preferred = (
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b",
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "qwen/qwen3-32b",
            "gemma2-9b-it",
        )
        try:
            available = {m.id for m in self.client.models.list().data}
            candidates = [
                m for m in sorted(available)
                if not any(x in m for x in ("whisper", "guard", "tts", "orpheus", "playai", "allam", "safeguard"))
            ]
            ordered = [m for m in preferred if m in available] + [m for m in candidates if m not in preferred]
            if ordered:
                self.fallback_models = ordered[1:4]
                return ordered[0]
        except Exception as e:
            nova_log.warning(f"_pick_model models.list() failed: {e}")
        self.fallback_models = ["openai/gpt-oss-20b", "qwen/qwen3.8-27b", "llama-3.3-70b-versatile"]
        return "openai/gpt-oss-120b"

    def _build_memory_context(self, user_text: str) -> str:
        parts: list[str] = []
        if self.context:
            ctx_lines = ", ".join(f"{k}={v}" for k, v in self.context.items())
            parts.append(f"[Recent Action Context]\n{ctx_lines}")
        facts = get_all_facts(user_id=self.user_id)
        if facts:
            fact_lines = ", ".join(f"{k}={v}" for k, v in facts.items())
            parts.append(f"Known user facts: {fact_lines}")
        recalled = search_memory(user_text, limit=4, user_id=self.user_id)
        if recalled:
            parts.append("Relevant past memory:\n" + "\n".join(recalled))
        return "\n".join(parts)

    def _unwrap_params(self, params: object) -> dict:
        if not isinstance(params, dict):
            return {}
        if set(params.keys()) == {"params"} and isinstance(params["params"], dict):
            return params["params"]
        return params

    def _normalize_actions(self, data: dict) -> list[dict]:
        raw_actions = data.get("actions")
        if isinstance(raw_actions, list) and raw_actions:
            normalized = []
            for item in raw_actions:
                if isinstance(item, dict):
                    act = str(item.get("action", "chat")).strip() or "chat"
                    if act.lower() in ("json", "none", "null"):
                        act = "chat"
                    normalized.append({
                        "action": act,
                        "params": self._unwrap_params(item.get("params")),
                    })
            if normalized:
                return normalized
        act = str(data.get("action", "chat")).strip() or "chat"
        if act.lower() in ("json", "none", "null"):
            act = "chat"
        return [{
            "action": act,
            "params": self._unwrap_params(data.get("params")),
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

    def _fast_local_route(self, user_text: str) -> dict | None:
        """Execute simple, unambiguous commands locally in <5ms without waiting for an LLM."""
        q = re.sub(r"[?!.,।]+$", "", user_text.lower().strip()).strip()
        if not q or len(q.split()) > 7:
            return None
        padded = f" {q} "
        if any(m in padded for m in _MULTI_STEP_MARKERS):
            return None

        # Time & Date (EN / Hinglish / HI) — checked before pronoun guard ("what time is it")
        if any(k in q for k in ("what time", "current time", "time kya", "kya time", "samay kya", "kitne baje", "time batao", "समय", "कितने बजे", "आज की तारीख", "what date", "today's date", "date kya")):
            return {"actions": [{"action": "get_time_date", "params": {}}], "reply": "Checking the time."}

        if any(m in padded for m in _PRONOUN_MARKERS):
            return None

        # Volume (EN / Hinglish / HI)
        if any(k in q for k in ("volume up", "increase volume", "turn up volume", "volume badhao", "awaaz badhao", "awaz badhao", "आवाज़ बढ़ाओ", "आवाज बढ़ाओ", "वॉल्यूम बढ़ाओ")):
            return {"actions": [{"action": "control_volume", "params": {"action": "up"}}], "reply": "Turning volume up."}
        if any(k in q for k in ("volume down", "decrease volume", "lower volume", "volume kam", "awaaz kam", "awaz kam", "आवाज़ कम", "आवाज कम", "वॉल्यूम कम")):
            return {"actions": [{"action": "control_volume", "params": {"action": "down"}}], "reply": "Turning volume down."}
        if q in ("mute", "unmute", "mute volume", "mute karo", "volume mute", "volume mute karo", "म्यूट", "म्यूट करो", "आवाज़ बंद"):
            return {"actions": [{"action": "control_volume", "params": {"action": "mute"}}], "reply": "Toggling mute."}

        # Screenshot
        if any(k in q for k in ("take screenshot", "take a screenshot", "screenshot lo", "screenshot lelo", "स्क्रीनशॉट")):
            return {"actions": [{"action": "take_screenshot", "params": {}}], "reply": "Taking a screenshot."}

        # Lock PC
        if q in ("lock pc", "lock laptop", "lock screen", "laptop lock karo", "pc lock karo", "screen lock karo", "लैपटॉप लॉक करो"):
            return {"actions": [{"action": "lock_pc", "params": {}}], "reply": "Locking your laptop."}

        # Notes & Reminders
        if q in ("show notes", "show my notes", "my notes", "get notes", "notes dikhao", "mere notes", "नोट्स दिखाओ"):
            return {"actions": [{"action": "get_notes", "params": {}}], "reply": "Fetching your notes."}
        if q in ("show reminders", "show my reminders", "my reminders", "get reminders", "reminders dikhao", "mere reminders", "रिमाइंडर दिखाओ"):
            return {"actions": [{"action": "get_reminders", "params": {}}], "reply": "Fetching your reminders."}

        # System info / battery
        if any(k in q for k in ("system info", "battery status", "check battery", "battery kitni", "ram usage", "बैटरी कितनी")):
            return {"actions": [{"action": "get_system_info", "params": {}}], "reply": "Checking system info."}

        # Open/close known apps (EN / Hinglish / HI)
        open_verbs = ("open ", "launch ", "start ", "kholo", "khol do", "open karo", "खोलो", "खोल दो")
        close_verbs = ("close ", "quit ", "exit ", "band karo", "band kar do", "बंद करो", "बंद कर दो")
        is_close = any(v in q for v in close_verbs)
        is_open = not is_close and any(v in q for v in open_verbs)
        if is_open or is_close:
            for alias, canonical in sorted(_APP_ALIASES.items(), key=lambda kv: -len(kv[0])):
                if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", q):
                    if is_close and canonical in ("mail", "gmail"):
                        return None
                    action_name = "close_app" if is_close else "open_app"
                    reply = f"Closing {canonical}." if is_close else f"Opening {canonical}."
                    return {"actions": [{"action": action_name, "params": {"app": canonical}}], "reply": reply}

        return None

    def _offline_fallback(self, user_text: str) -> dict | None:
        """Handle basic commands offline when LLM/network is unavailable."""
        fast = self._fast_local_route(user_text)
        if fast is not None:
            return fast
        q = user_text.lower().strip()
        if any(k in q for k in ("time", "date", "tarikh", "samay", "baje")):
            return {"actions": [{"action": "get_time_date", "params": {}}], "reply": "Checking current time and date."}
        if any(k in q for k in ("system info", "battery", "ram", "disk")):
            return {"actions": [{"action": "get_system_info", "params": {}}], "reply": "Checking system info."}
        if q.startswith("open "):
            target = q[5:].strip()
            for app in ("notepad", "calculator", "paint", "cmd", "explorer", "chrome", "edge", "vscode", "whatsapp"):
                if app in target:
                    return {"actions": [{"action": "open_app", "params": {"app": app}}], "reply": f"Opening {app}."}
        return None

    def _call_model_with_tools(self, model_id: str, messages: list[dict[str, str]]) -> tuple[dict, object]:
        """Use native Groq/OpenAI tool calling when supported."""
        tools = get_tool_schemas()
        create_kwargs: dict = {
            "model": model_id,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.2,
            "max_tokens": 1536,
        }
        if "gpt-oss" in model_id:
            create_kwargs["reasoning_effort"] = "low"
        try:
            response = self.client.chat.completions.create(**create_kwargs)
        except TypeError:
            create_kwargs.pop("reasoning_effort", None)
            response = self.client.chat.completions.create(**create_kwargs)

        msg = response.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []
        if tool_calls:
            actions = []
            for tc in tool_calls:
                fn = tc.function
                if str(fn.name).strip().lower() in ("json", "none", "null"):
                    raise ValueError(f"Model attempted invalid tool name: {fn.name}")
                try:
                    params = json.loads(fn.arguments or "{}")
                except Exception:
                    params = {}
                actions.append({"action": fn.name, "params": self._unwrap_params(params)})
            reply = (msg.content or "").strip() or f"Running {actions[0]['action'].replace('_', ' ')}."
            return {"actions": actions, "reply": reply}, response

        raw = (msg.content or "").strip()
        if not raw:
            raise ValueError("Empty model response")
        # Plain text chat reply (no tool call)
        if not raw.startswith("{"):
            return {"actions": [{"action": "chat", "params": {}}], "reply": raw}, response
        return self._parse_json_reply(raw), response

    def _call_model(self, model_id: str, messages: list[dict[str, str]], use_json_mode: bool = True) -> tuple[dict, object]:
        create_kwargs: dict = {
            "model": model_id,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 1536,
        }
        if use_json_mode:
            create_kwargs["response_format"] = {"type": "json_object"}
        if "gpt-oss" in model_id:
            create_kwargs["reasoning_effort"] = "low"

        try:
            response = self.client.chat.completions.create(**create_kwargs)
        except TypeError:
            create_kwargs.pop("reasoning_effort", None)
            response = self.client.chat.completions.create(**create_kwargs)
        raw = (response.choices[0].message.content or "").strip()
        return self._parse_json_reply(raw), response

    def think(self, user_text: str) -> dict:
        t0 = time.perf_counter()
        blocked, reason = check_prompt_injection(user_text)
        if blocked:
            latency_ms = (time.perf_counter() - t0) * 1000
            log_trace(
                event="brain.think",
                query=redact_pii(user_text),
                route="blocked",
                latency_ms=latency_ms,
                model=self.model,
                status="blocked",
            )
            log_event("brain.blocked", query=user_text, reason=reason)
            return {
                "action": "chat",
                "params": {},
                "actions": [{"action": "chat", "params": {}}],
                "reply": reason,
                "route": "blocked",
                "latency_ms": round(latency_ms, 2),
            }

        self.history.append({"role": "user", "content": user_text})

        # Fast local router for simple unambiguous commands (<5ms, zero LLM latency)
        local_hit = self._fast_local_route(user_text)
        if local_hit is not None:
            actions = self._normalize_actions(local_hit)
            reply = str(local_hit.get("reply", "")).strip() or "Okay."
            latency_ms = (time.perf_counter() - t0) * 1000
            self.history.append({"role": "assistant", "content": reply})
            try:
                save_message("user", user_text, user_id=self.user_id)
                save_message("assistant", reply, user_id=self.user_id)
            except Exception:
                pass
            log_trace(
                event="brain.think",
                query=redact_pii(user_text),
                route="local",
                latency_ms=latency_ms,
                model="local_router",
                tokens_est=0,
                retrieved_count=0,
                status="ok",
            )
            log_event("brain.think", query=user_text, route="local", action=actions[0]["action"], latency_ms=round(latency_ms, 2))
            return {
                "action": actions[0]["action"],
                "params": actions[0]["params"],
                "actions": actions,
                "reply": reply,
                "route": "local",
                "latency_ms": round(latency_ms, 2),
            }

        route = route_query(user_text)
        try:
            retrieved = search_memory(user_text, limit=4, user_id=self.user_id) if route == "rag" else []
        except Exception as e:
            nova_log.warning(f"search_memory failed: {e}")
            retrieved = []
        try:
            facts = get_all_facts(user_id=self.user_id)
        except Exception as e:
            nova_log.warning(f"get_all_facts failed: {e}")
            facts = {}
        parts: list[str] = []
        if self.context:
            parts.append("[Recent Action Context]\n" + ", ".join(f"{k}={v}" for k, v in self.context.items()))
        if facts:
            parts.append("Known user facts: " + ", ".join(f"{k}={v}" for k, v in facts.items()))
        if retrieved:
            parts.append("Relevant past memory:\n" + "\n".join(retrieved))
        memory_context = "\n".join(parts)

        tool_system = f"{TOOL_SYSTEM_PROMPT}\n\n{memory_context}" if memory_context else TOOL_SYSTEM_PROMPT
        json_system = f"{JSON_SYSTEM_PROMPT}\n\n{memory_context}" if memory_context else JSON_SYSTEM_PROMPT

        tool_messages = [{"role": "system", "content": tool_system}, *self.history[-10:]]
        json_messages = [{"role": "system", "content": json_system}, *self.history[-10:]]

        used_model = self.model
        try:
            data = None
            response = None
            last_err: Exception | None = None
            attempts = [
                ("tools", self.model, False),
                ("json", self.model, True),
            ] + [("tools", m, False) for m in self.fallback_models[:2]] + [("json", m, True) for m in self.fallback_models]
            for mode, candidate_model, json_mode in attempts:
                try:
                    used_model = candidate_model
                    if mode == "tools":
                        data, response = self._call_model_with_tools(candidate_model, tool_messages)
                    else:
                        data, response = self._call_model(candidate_model, json_messages, use_json_mode=json_mode)
                    break
                except Exception as err:
                    last_err = err
                    nova_log.warning(f"Model {candidate_model} ({mode}, json={json_mode}) failed: {err}")
            if data is None or response is None:
                offline = self._offline_fallback(user_text)
                if offline is not None:
                    actions = self._normalize_actions(offline)
                    latency_ms = (time.perf_counter() - t0) * 1000
                    log_event("brain.think", query=user_text, route="offline", action=actions[0]["action"], latency_ms=round(latency_ms, 2))
                    return {
                        "action": actions[0]["action"],
                        "params": actions[0]["params"],
                        "actions": actions,
                        "reply": offline["reply"],
                        "route": "offline",
                        "latency_ms": round(latency_ms, 2),
                    }
                raise last_err or RuntimeError("All Groq models failed")

            actions = self._normalize_actions(data)
            reply = str(data.get("reply", "")).strip() or "Okay."
            self.last_error = ""
            if used_model != self.model:
                self.model = used_model
            self.history.append({"role": "assistant", "content": reply})
            try:
                save_message("user", user_text, user_id=self.user_id)
                save_message("assistant", reply, user_id=self.user_id)
            except Exception as e:
                nova_log.warning(f"save_message failed: {e}")

            usage = getattr(response, "usage", None)
            tokens_est = int(getattr(usage, "total_tokens", 0) or (len(user_text) + len(reply)) // 4)
            latency_ms = (time.perf_counter() - t0) * 1000
            log_trace(
                event="brain.think",
                query=redact_pii(user_text),
                route=route,
                latency_ms=latency_ms,
                model=used_model,
                tokens_est=tokens_est,
                retrieved_count=len(retrieved),
                status="ok",
            )
            log_event("brain.think", query=user_text, route="llm", model=used_model, action=actions[0]["action"], latency_ms=round(latency_ms, 2))

            return {
                "action": actions[0]["action"],
                "params": actions[0]["params"],
                "actions": actions,
                "reply": reply,
                "route": "llm",
                "latency_ms": round(latency_ms, 2),
            }
        except Exception as e:
            self.last_error = f"{used_model}: {type(e).__name__}: {str(e)[:180]}"
            nova_log.error(f"brain.think failed on {used_model}: {e}")
            log_event("brain.error", query=user_text, model=used_model, error=str(e))
            print(f"(AI Error: {e})")
            if self.history and self.history[-1].get("role") == "user":
                self.history.pop()
            latency_ms = (time.perf_counter() - t0) * 1000
            log_trace(
                event="brain.think",
                query=redact_pii(user_text),
                route=route,
                latency_ms=latency_ms,
                model=used_model,
                status="error",
            )
            return {
                "action": "chat",
                "params": {},
                "actions": [{"action": "chat", "params": {}}],
                "reply": "Sorry, mujhe samajhne mein dikkat aayi. Kya aap dubara bol sakte hain?",
                "route": "error",
                "latency_ms": round(latency_ms, 2),
            }
