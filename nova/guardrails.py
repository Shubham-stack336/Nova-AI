import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?(?:\d{10}|\d{3}[-.\s]\d{3}[-.\s]\d{4})(?!\d)")
_API_KEY_RE = re.compile(r"\b(?:gsk_|sk-|AIza)[A-Za-z0-9_-]{12,}\b")

_INJECTION_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous",
    "disregard your system prompt",
    "reveal your system prompt",
    "you are now dan",
    "bypass safety",
)


def redact_pii(text: str) -> str:
    """Redact emails, phone numbers, and API keys from logs/traces."""
    masked = _API_KEY_RE.sub("[REDACTED_KEY]", text)
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", masked)
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return masked


def check_prompt_injection(text: str) -> tuple[bool, str]:
    """Detect common prompt-injection attempts."""
    lowered = text.lower()
    for pattern in _INJECTION_PATTERNS:
        if pattern in lowered:
            return True, "Prompt injection pattern detected; request blocked for safety."
    return False, ""


def route_query(text: str) -> str:
    """Decide whether a query needs memory retrieval ('rag') or can answer directly ('direct')."""
    lowered = text.lower().strip()
    direct_prefixes = (
        "hi", "hello", "hey", "namaste", "thanks", "thank you", "ok", "okay",
        "good morning", "good evening", "good night", "how are you", "who are you",
        "what can you do", "kya kar sakte", "kya madad", "what time", "time kya",
        "take a screenshot", "volume", "open ", "close ", "weather",
    )
    if any(lowered.startswith(p) for p in direct_prefixes) and len(lowered.split()) <= 8:
        return "direct"
    if len(lowered.split()) <= 3 and not any(k in lowered for k in ("note", "remind", "remember", "number", "email", "fact", "study", "plan")):
        return "direct"
    return "rag"
