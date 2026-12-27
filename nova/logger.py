from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import threading

LOG_FILE = Path("nova.log")
EVENT_LOG_FILE = Path("nova_events.jsonl")
_event_lock = threading.Lock()


def get_logger(name: str = "nova") -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger


nova_log = get_logger("nova")


def log_event(event: str, **fields) -> None:
    """Append a structured JSONL event (command, heard transcript, action, verification, error)."""
    try:
        from nova.guardrails import redact_pii

        cleaned: dict = {}
        for k, v in fields.items():
            if isinstance(v, str):
                cleaned[k] = redact_pii(v)[:500]
            else:
                cleaned[k] = v
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **cleaned,
        }
        with _event_lock:
            with EVENT_LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass
