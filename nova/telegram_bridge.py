"""Optional Telegram Bot bridge for remote Nova AI control (zero extra dependencies)."""
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from nova.logger import nova_log


def _tg_call(token: str, method: str, payload: dict | None = None, timeout: int = 30) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def start_telegram_bridge(command_handler) -> bool:
    """Start Telegram long-polling in a daemon thread if TELEGRAM_BOT_TOKEN is set."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return False
    allowed_chat = os.getenv("TELEGRAM_ALLOWED_CHAT_ID", "").strip()

    def _poll_loop() -> None:
        offset = 0
        nova_log.info("Telegram bridge started.")
        while True:
            try:
                resp = _tg_call(
                    token,
                    "getUpdates",
                    {"offset": offset, "timeout": 20},
                    timeout=25,
                )
                for upd in resp.get("result", []):
                    offset = max(offset, upd["update_id"] + 1)
                    msg = upd.get("message") or {}
                    chat_id = str(msg.get("chat", {}).get("id", ""))
                    text = (msg.get("text") or "").strip()
                    if not chat_id or not text:
                        continue
                    if allowed_chat and chat_id != allowed_chat:
                        _tg_call(token, "sendMessage", {"chat_id": chat_id, "text": "Unauthorized chat ID."})
                        continue
                    reply = command_handler(text, False) or "Done."
                    _tg_call(token, "sendMessage", {"chat_id": chat_id, "text": reply[:4000]})
            except Exception as e:
                nova_log.warning(f"Telegram poll error: {e}")
                time.sleep(5)

    threading.Thread(target=_poll_loop, daemon=True).start()
    return True
