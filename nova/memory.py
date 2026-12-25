from collections import Counter
from datetime import datetime, timedelta
import math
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


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9_]{2,}", text.lower())


def _char_trigrams(text: str) -> Counter:
    cleaned = f" {text.lower()} "
    return Counter(cleaned[i : i + 3] for i in range(max(0, len(cleaned) - 2)))


def _cosine_sim(c1: Counter, c2: Counter) -> float:
    if not c1 or not c2:
        return 0.0
    dot = sum(c1[k] * c2[k] for k in c1 if k in c2)
    if dot == 0:
        return 0.0
    n1 = math.sqrt(sum(v * v for v in c1.values()))
    n2 = math.sqrt(sum(v * v for v in c2.values()))
    return dot / (n1 * n2) if n1 and n2 else 0.0


def hybrid_rank_documents(query: str, docs: list[str], top_k: int = 5) -> list[tuple[str, float]]:
    """Hybrid BM25 keyword + trigram cosine similarity with Reciprocal Rank Fusion (RRF)."""
    if not docs or not query.strip():
        return []

    q_tokens = _tokenize(query)
    doc_tokens_list = [_tokenize(d) for d in docs]
    avg_dl = sum(len(t) for t in doc_tokens_list) / max(len(docs), 1)
    n_docs = len(docs)

    # Document frequency for BM25
    df: Counter = Counter()
    for toks in doc_tokens_list:
        for t in set(toks):
            df[t] += 1

    k1, b = 1.5, 0.75
    bm25_scores: list[float] = []
    for toks in doc_tokens_list:
        tf = Counter(toks)
        dl = len(toks) or 1
        score = 0.0
        for qt in q_tokens:
            if tf[qt] == 0:
                continue
            idf = math.log((n_docs - df[qt] + 0.5) / (df[qt] + 0.5) + 1.0)
            denom = tf[qt] + k1 * (1 - b + b * (dl / avg_dl))
            score += idf * (tf[qt] * (k1 + 1)) / denom
        bm25_scores.append(score)

    q_tri = _char_trigrams(query)
    cos_scores = [_cosine_sim(q_tri, _char_trigrams(d)) for d in docs]

    bm25_ranks = {idx: rank for rank, idx in enumerate(sorted(range(n_docs), key=lambda i: bm25_scores[i], reverse=True))}
    cos_ranks = {idx: rank for rank, idx in enumerate(sorted(range(n_docs), key=lambda i: cos_scores[i], reverse=True))}

    rrf_k = 60.0
    fused: list[tuple[int, float]] = []
    for idx in range(n_docs):
        if bm25_scores[idx] == 0.0 and cos_scores[idx] < 0.08:
            continue
        rrf = (1.0 / (rrf_k + bm25_ranks[idx] + 1)) + (1.0 / (rrf_k + cos_ranks[idx] + 1))
        # Lightweight exact-substring reranker boost
        boost = 0.02 if query.lower().strip() in docs[idx].lower() else 0.0
        fused.append((idx, rrf + boost))

    fused.sort(key=lambda x: x[1], reverse=True)
    return [(docs[idx], round(score, 5)) for idx, score in fused[:top_k]]


def search_memory(query: str, limit: int = 5) -> list[str]:
    """Hybrid BM25 + cosine RRF search across notes and chat history."""
    with _get_connection() as conn:
        note_rows = conn.execute(
            "SELECT content, created_at FROM notes ORDER BY id DESC LIMIT 100"
        ).fetchall()
        msg_rows = conn.execute(
            "SELECT role, content, created_at FROM messages ORDER BY id DESC LIMIT 200"
        ).fetchall()

    corpus: list[str] = []
    for r in note_rows:
        corpus.append(f"[Note {r['created_at']}] {r['content']}")
    for r in msg_rows:
        corpus.append(f"[{r['role']} {r['created_at']}] {r['content']}")

    ranked = hybrid_rank_documents(query, corpus, top_k=limit)
    return [doc for doc, _ in ranked]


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


init_db()
