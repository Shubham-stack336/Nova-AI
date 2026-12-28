from collections import Counter
from datetime import datetime, timedelta
import math
import os
import re
import sqlite3
from dotenv import load_dotenv

load_dotenv()

DB_PATH = "nova_memory.db"
_raw_db_url = os.getenv("DATABASE_URL", "").strip().strip("'\"")
if _raw_db_url.startswith("psql "):
    _raw_db_url = _raw_db_url[5:].strip().strip("'\"")
DATABASE_URL = _raw_db_url
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))


def _ph() -> str:
    return "%s" if USE_POSTGRES else "?"


def _get_connection():
    if USE_POSTGRES:
        import psycopg2
        from psycopg2.extras import RealDictCursor
        return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _execute(sql: str, params: tuple = (), fetch: str | None = None):
    conn = _get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        if fetch == "all":
            rows = cur.fetchall()
            conn.commit()
            return rows
        if fetch == "one":
            row = cur.fetchone()
            conn.commit()
            return row
        conn.commit()
        return None
    finally:
        conn.close()


def init_db() -> None:
    """Create tables in Neon Postgres or local SQLite."""
    global USE_POSTGRES
    if USE_POSTGRES:
        try:
            _init_tables(is_pg=True)
            return
        except Exception as e:
            print(f"(Postgres init failed: {e}. Falling back to SQLite...)")
            USE_POSTGRES = False
    _init_tables(is_pg=False)


def _init_tables(is_pg: bool) -> None:
    id_col = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    _execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    _execute(
        """
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            os_name TEXT DEFAULT '',
            token_hash TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    _execute(
        """
        CREATE TABLE IF NOT EXISTS pairing_codes (
            code TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            claimed INTEGER DEFAULT 0
        )
        """
    )
    _execute(
        f"""
        CREATE TABLE IF NOT EXISTS messages (
            id {id_col},
            user_id TEXT NOT NULL DEFAULT 'default',
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    _execute(
        f"""
        CREATE TABLE IF NOT EXISTS notes (
            id {id_col},
            user_id TEXT NOT NULL DEFAULT 'default',
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    _execute(
        f"""
        CREATE TABLE IF NOT EXISTS reminders (
            id {id_col},
            user_id TEXT NOT NULL DEFAULT 'default',
            text TEXT NOT NULL,
            remind_time TEXT DEFAULT '',
            due_at TEXT DEFAULT '',
            triggered INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    _execute(
        """
        CREATE TABLE IF NOT EXISTS facts (
            user_id TEXT NOT NULL DEFAULT 'default',
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, key)
        )
        """
    )
    if not is_pg:
        for tbl in ("messages", "notes", "reminders"):
            t_cols = {row["name"] for row in _execute(f"PRAGMA table_info({tbl})", fetch="all")}
            if "user_id" not in t_cols:
                _execute(f"ALTER TABLE {tbl} ADD COLUMN user_id TEXT NOT NULL DEFAULT 'default'")

        rem_cols = {row["name"] for row in _execute("PRAGMA table_info(reminders)", fetch="all")}
        if "due_at" not in rem_cols:
            _execute("ALTER TABLE reminders ADD COLUMN due_at TEXT DEFAULT ''")
        if "triggered" not in rem_cols:
            _execute("ALTER TABLE reminders ADD COLUMN triggered INTEGER DEFAULT 0")

        fact_cols = {row["name"] for row in _execute("PRAGMA table_info(facts)", fetch="all")}
        if "user_id" not in fact_cols:
            _execute("ALTER TABLE facts RENAME TO facts_legacy")
            _execute(
                """
                CREATE TABLE facts (
                    user_id TEXT NOT NULL DEFAULT 'default',
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, key)
                )
                """
            )
            _execute(
                "INSERT INTO facts (user_id, key, value, updated_at) SELECT 'default', key, value, updated_at FROM facts_legacy"
            )
            _execute("DROP TABLE facts_legacy")
    else:
        for tbl in ("messages", "notes", "reminders"):
            _execute(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT 'default'")
        _execute("ALTER TABLE facts ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT 'default'")
        try:
            _execute("ALTER TABLE facts DROP CONSTRAINT IF EXISTS facts_pkey")
            _execute("ALTER TABLE facts ADD PRIMARY KEY (user_id, key)")
        except Exception:
            pass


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


def save_message(role: str, content: str, user_id: str = "default") -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    p = _ph()
    _execute(
        f"INSERT INTO messages (user_id, role, content, created_at) VALUES ({p}, {p}, {p}, {p})",
        (user_id or "default", role, content, now),
    )


def get_recent_messages(limit: int = 10, user_id: str = "default") -> list[dict[str, str]]:
    """Load recent chat history in chronological order for a user."""
    p = _ph()
    rows = _execute(
        f"SELECT role, content FROM messages WHERE user_id = {p} ORDER BY id DESC LIMIT {p}",
        (user_id or "default", limit),
        fetch="all",
    )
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
        if bm25_scores[idx] == 0.0 and cos_scores[idx] < 0.22:
            continue
        rrf = (1.0 / (rrf_k + bm25_ranks[idx] + 1)) + (1.0 / (rrf_k + cos_ranks[idx] + 1))
        boost = 0.02 if query.lower().strip() in docs[idx].lower() else 0.0
        fused.append((idx, rrf + boost))

    fused.sort(key=lambda x: x[1], reverse=True)
    return [(docs[idx], round(score, 5)) for idx, score in fused[:top_k]]


def search_memory(query: str, limit: int = 5, user_id: str = "default") -> list[str]:
    """Hybrid BM25 + cosine RRF search across notes and chat history for a user."""
    p = _ph()
    uid = user_id or "default"
    note_rows = _execute(f"SELECT content, created_at FROM notes WHERE user_id = {p} ORDER BY id DESC LIMIT 100", (uid,), fetch="all")
    msg_rows = _execute(f"SELECT role, content, created_at FROM messages WHERE user_id = {p} ORDER BY id DESC LIMIT 200", (uid,), fetch="all")

    corpus: list[str] = []
    for r in note_rows:
        corpus.append(f"[Note {r['created_at']}] {r['content']}")
    for r in msg_rows:
        corpus.append(f"[{r['role']} {r['created_at']}] {r['content']}")

    ranked = hybrid_rank_documents(query, corpus, top_k=limit)
    return [doc for doc, _ in ranked]


def save_fact(key: str, value: str, user_id: str = "default") -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    clean_key = key.strip().lower().replace(" ", "_")
    if not clean_key or not value.strip():
        return
    p = _ph()
    _execute(
        f"""
        INSERT INTO facts (user_id, key, value, updated_at)
        VALUES ({p}, {p}, {p}, {p})
        ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
        """,
        (user_id or "default", clean_key, value.strip(), now),
    )


def get_all_facts(user_id: str = "default") -> dict[str, str]:
    p = _ph()
    rows = _execute(
        f"SELECT key, value FROM facts WHERE user_id = {p} ORDER BY updated_at DESC",
        (user_id or "default",),
        fetch="all",
    )
    return {row["key"]: row["value"] for row in rows}


def delete_fact(key: str, user_id: str = "default") -> bool:
    clean_key = key.strip().lower().replace(" ", "_")
    if not clean_key:
        return False
    p = _ph()
    _execute(f"DELETE FROM facts WHERE user_id = {p} AND key = {p}", (user_id or "default", clean_key))
    return True


def add_note(content: str, user_id: str = "default") -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    p = _ph()
    _execute(f"INSERT INTO notes (user_id, content, created_at) VALUES ({p}, {p}, {p})", (user_id or "default", content, now))


def list_notes(limit: int = 5, user_id: str = "default") -> list[str]:
    p = _ph()
    rows = _execute(
        f"SELECT content FROM notes WHERE user_id = {p} ORDER BY id DESC LIMIT {p}",
        (user_id or "default", limit),
        fetch="all",
    )
    return [row["content"] for row in rows]


def add_reminder(text: str, remind_time: str = "", user_id: str = "default") -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    due_at = _parse_due_at(remind_time)
    p = _ph()
    _execute(
        f"INSERT INTO reminders (user_id, text, remind_time, due_at, triggered, created_at) VALUES ({p}, {p}, {p}, {p}, 0, {p})",
        (user_id or "default", text, remind_time, due_at, now),
    )


def list_reminders(limit: int = 5, user_id: str = "default") -> list[tuple[str, str]]:
    p = _ph()
    rows = _execute(
        f"SELECT text, remind_time FROM reminders WHERE user_id = {p} ORDER BY id DESC LIMIT {p}",
        (user_id or "default", limit),
        fetch="all",
    )
    return [(row["text"], row["remind_time"]) for row in rows]


def get_due_reminders(user_id: str | None = "default") -> list[dict[str, str | int]]:
    """Return untriggered reminders whose due_at <= now."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    p = _ph()
    if user_id:
        rows = _execute(
            f"""
            SELECT id, text, remind_time, due_at
            FROM reminders
            WHERE user_id = {p} AND triggered = 0 AND due_at != '' AND due_at <= {p}
            ORDER BY id ASC
            """,
            (user_id, now_str),
            fetch="all",
        )
    else:
        rows = _execute(
            f"""
            SELECT id, text, remind_time, due_at
            FROM reminders
            WHERE triggered = 0 AND due_at != '' AND due_at <= {p}
            ORDER BY id ASC
            """,
            (now_str,),
            fetch="all",
        )
    return [
        {"id": row["id"], "text": row["text"], "remind_time": row["remind_time"]}
        for row in rows
    ]


def mark_reminder_triggered(reminder_id: int) -> None:
    p = _ph()
    _execute(f"UPDATE reminders SET triggered = 1 WHERE id = {p}", (reminder_id,))


init_db()
