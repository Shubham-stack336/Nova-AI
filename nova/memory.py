from datetime import datetime, timedelta
import re
import sqlite3

DB_PATH = "nova_memory.db"


def _get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create tables and run lightweight migrations if needed."""
    with _get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                remind_time TEXT DEFAULT '',
                due_at TEXT DEFAULT '',
                triggered INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS facts (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(reminders)").fetchall()
        }
        if "due_at" not in cols:
            conn.execute("ALTER TABLE reminders ADD COLUMN due_at TEXT DEFAULT ''")
        if "triggered" not in cols:
            conn.execute("ALTER TABLE reminders ADD COLUMN triggered INTEGER DEFAULT 0")
        conn.commit()


def _parse_due_at(remind_time: str) -> str:
    """Best-effort parser for times like '5:30 PM', '17:30', or 'in 5 minutes'."""
    raw = remind_time.strip().lower()
    if not raw:
        return ""
    now = datetime.now()

    rel_match = re.search(r"in\s+(\d+)\s*(min|minute|minutes|hour|hours|hr|hrs)", raw)
    if rel_match:
        amount = int(rel_match.group(1))
        unit = rel_match.group(2)
        delta = timedelta(hours=amount) if unit.startswith(("h", "hr")) else timedelta(minutes=amount)
        return (now + delta).strftime("%Y-%m-%d %H:%M")

    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M", "%I %p", "%I%p"):
        try:
            parsed = datetime.strptime(raw.upper(), fmt)
            candidate = now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
            if candidate <= now:
                candidate += timedelta(days=1)
            return candidate.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return ""


def save_message(role: str, content: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _get_connection() as conn:
        conn.execute(
            "INSERT INTO messages (role, content, created_at) VALUES (?, ?, ?)",
            (role, content, now),
        )
        conn.commit()


def get_recent_messages(limit: int = 10) -> list[dict[str, str]]:
    """Load recent chat history in chronological order."""
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]


def search_memory(query: str, limit: int = 5) -> list[str]:
    """Search older messages and notes for relevant context."""
    tokens = [t for t in re.findall(r"[a-zA-Z0-9_]{3,}", query.lower())][:5]
    if not tokens:
        return []

    results: list[str] = []
    with _get_connection() as conn:
        like_clauses = " OR ".join("LOWER(content) LIKE ?" for _ in tokens)
        params = [f"%{t}%" for t in tokens]
        note_rows = conn.execute(
            f"SELECT content, created_at FROM notes WHERE {like_clauses} ORDER BY id DESC LIMIT ?",
            [*params, limit],
        ).fetchall()
        for r in note_rows:
            results.append(f"[Note {r['created_at']}] {r['content']}")

        msg_rows = conn.execute(
            f"SELECT role, content, created_at FROM messages WHERE {like_clauses} ORDER BY id DESC LIMIT ?",
            [*params, limit],
        ).fetchall()
        for r in msg_rows:
            results.append(f"[{r['role']} {r['created_at']}] {r['content']}")
    return results[:limit]


def save_fact(key: str, value: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    clean_key = key.strip().lower().replace(" ", "_")
    if not clean_key or not value.strip():
        return
    with _get_connection() as conn:
        conn.execute(
            """
            INSERT INTO facts (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (clean_key, value.strip(), now),
        )
        conn.commit()


def get_all_facts() -> dict[str, str]:
    with _get_connection() as conn:
        rows = conn.execute("SELECT key, value FROM facts ORDER BY updated_at DESC").fetchall()
    return {row["key"]: row["value"] for row in rows}


def add_note(content: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _get_connection() as conn:
        conn.execute(
            "INSERT INTO notes (content, created_at) VALUES (?, ?)",
            (content, now),
        )
        conn.commit()


def list_notes(limit: int = 5) -> list[str]:
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT content FROM notes ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [row["content"] for row in rows]


def add_reminder(text: str, remind_time: str = "") -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    due_at = _parse_due_at(remind_time)
    with _get_connection() as conn:
        conn.execute(
            "INSERT INTO reminders (text, remind_time, due_at, triggered, created_at) VALUES (?, ?, ?, 0, ?)",
            (text, remind_time, due_at, now),
        )
        conn.commit()


def list_reminders(limit: int = 5) -> list[tuple[str, str]]:
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT text, remind_time FROM reminders ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [(row["text"], row["remind_time"]) for row in rows]


def get_due_reminders() -> list[dict[str, str | int]]:
    """Return untriggered reminders whose due_at <= now."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    with _get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, text, remind_time, due_at
            FROM reminders
            WHERE triggered = 0 AND due_at != '' AND due_at <= ?
            ORDER BY id ASC
            """,
            (now_str,),
        ).fetchall()
    return [
        {"id": row["id"], "text": row["text"], "remind_time": row["remind_time"]}
        for row in rows
    ]


def mark_reminder_triggered(reminder_id: int) -> None:
    with _get_connection() as conn:
        conn.execute("UPDATE reminders SET triggered = 1 WHERE id = ?", (reminder_id,))
        conn.commit()
