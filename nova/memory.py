from datetime import datetime
import sqlite3

DB_PATH = "nova_memory.db"


def _get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create tables if they do not exist yet."""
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
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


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
    with _get_connection() as conn:
        conn.execute(
            "INSERT INTO reminders (text, remind_time, created_at) VALUES (?, ?, ?)",
            (text, remind_time, now),
        )
        conn.commit()


def list_reminders(limit: int = 5) -> list[tuple[str, str]]:
    with _get_connection() as conn:
        rows = conn.execute(
            "SELECT text, remind_time FROM reminders ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [(row["text"], row["remind_time"]) for row in rows]