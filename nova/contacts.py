import json
from pathlib import Path

CONTACTS_FILE = Path("contacts.json")


def load_contacts() -> list[dict[str, str]]:
    """Load contacts from contacts.json."""
    if not CONTACTS_FILE.exists():
        return []
    try:
        data = json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def find_contacts(query: str) -> list[dict[str, str]]:
    """Find all contacts matching a name, email, or phone (case-insensitive)."""
    q = query.strip().lower()
    if not q:
        return []
    contacts = load_contacts()
    exact = [c for c in contacts if c.get("name", "").strip().lower() == q]
    if exact:
        return exact
    return [
        c
        for c in contacts
        if q in c.get("name", "").lower()
        or q in c.get("email", "").lower()
        or q in c.get("phone", "").lower()
    ]
