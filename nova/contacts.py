import json
from pathlib import Path

CONTACTS_FILE = Path("contacts.json")


def load_contacts() -> list[dict]:
    """Load contacts from contacts.json."""
    if not CONTACTS_FILE.exists():
        return []
    try:
        data = json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _get_nicknames(contact: dict) -> list[str]:
    raw = contact.get("nicknames") or contact.get("aliases") or []
    if isinstance(raw, str):
        return [x.strip().lower() for x in raw.split(",") if x.strip()]
    if isinstance(raw, list):
        return [str(x).strip().lower() for x in raw if str(x).strip()]
    return []


def find_contacts(query: str) -> list[dict]:
    """Find contacts matching name, nickname/alias, email, or phone (case-insensitive)."""
    q = query.strip().lower()
    if not q:
        return []
    contacts = load_contacts()

    # 1. Exact name match
    exact = [c for c in contacts if str(c.get("name", "")).strip().lower() == q]
    if exact:
        return exact

    # 2. Exact nickname/alias match
    nick_exact = [c for c in contacts if q in _get_nicknames(c)]
    if nick_exact:
        return nick_exact

    # 3. Check learned nickname facts (e.g. nickname_bhai = Rahul Verma)
    try:
        from nova.memory import get_all_facts

        facts = get_all_facts()
        alias_target = (
            facts.get(f"nickname_{q.replace(' ', '_')}")
            or facts.get(f"alias_{q.replace(' ', '_')}")
            or ""
        ).strip().lower()
        if alias_target:
            mapped = [c for c in contacts if str(c.get("name", "")).strip().lower() == alias_target]
            if mapped:
                return mapped
    except Exception:
        pass

    # 4. Partial match across name, nicknames, email, phone
    return [
        c
        for c in contacts
        if q in str(c.get("name", "")).lower()
        or any(q in nick for nick in _get_nicknames(c))
        or q in str(c.get("email", "")).lower()
        or q in str(c.get("phone", "")).lower()
    ]


def save_contact_nickname(name: str, nickname: str) -> str:
    """Persist a nickname/alias for a contact in contacts.json and memory facts."""
    clean_name = (name or "").strip()
    clean_nick = (nickname or "").strip()
    if not clean_name or not clean_nick:
        return "Contact name aur nickname dono batayein."

    contacts = load_contacts()
    matched = None
    for c in contacts:
        if str(c.get("name", "")).strip().lower() == clean_name.lower():
            matched = c
            break
    if matched is None:
        return f"'{clean_name}' contact contacts.json mein nahi mila."

    existing = _get_nicknames(matched)
    if clean_nick.lower() not in existing:
        existing.append(clean_nick.lower())
        matched["nicknames"] = existing
        CONTACTS_FILE.write_text(json.dumps(contacts, indent=2, ensure_ascii=False), encoding="utf-8")

    try:
        from nova.memory import save_fact

        save_fact(f"nickname_{clean_nick.lower().replace(' ', '_')}", str(matched["name"]))
    except Exception:
        pass
    return f"Yaad rakh liya: '{clean_nick}' matlab {matched['name']}."
