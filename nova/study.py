"""Study assistant for Nova AI: timetable, DSA reminders, quizzes, and progress tracking."""
from datetime import datetime
import random
from nova.memory import _execute, _ph

DSA_QUIZ_BANK: list[dict[str, str]] = [
    {"topic": "arrays", "q": "Two Sum problem ka optimal time complexity hash map ke saath kya hota hai?", "a": "O(n) time, O(n) space."},
    {"topic": "trees", "q": "Binary Search Tree (BST) ka kaunsa traversal sorted order mein elements deta hai?", "a": "Inorder traversal (Left, Root, Right)."},
    {"topic": "graphs", "q": "Unweighted graph mein shortest path dhoondhne ke liye kaunsa algorithm use hota hai?", "a": "Breadth-First Search (BFS)."},
    {"topic": "dp", "q": "Dynamic Programming ke do main properties kya hain?", "a": "Overlapping Subproblems aur Optimal Substructure."},
    {"topic": "sorting", "q": "Merge Sort ka worst-case time complexity kya hai?", "a": "O(n log n)."},
    {"topic": "stack", "q": "Valid Parentheses check karne ke liye kaunsa data structure best hai?", "a": "Stack (LIFO)."},
]


def _ensure_study_table() -> None:
    _execute(
        """
        CREATE TABLE IF NOT EXISTS study_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL DEFAULT 'default',
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            schedule TEXT DEFAULT '',
            status TEXT DEFAULT 'pending',
            created_at TEXT NOT NULL
        )
        """
    )


def add_study_task(title: str = "", schedule: str = "", kind: str = "dsa", user_id: str = "default") -> str:
    t = (title or "").strip()
    if not t:
        return "Study task ya timetable entry ka title batayein."
    _ensure_study_table()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    p = _ph()
    _execute(
        f"INSERT INTO study_items (user_id, kind, title, schedule, status, created_at) VALUES ({p}, {p}, {p}, {p}, 'pending', {p})",
        (user_id or "default", (kind or "dsa").lower(), t, (schedule or "").strip(), now),
    )
    return f"Study {kind} add ho gaya: {t}" + (f" ({schedule})" if schedule else "")


def get_study_plan(user_id: str = "default") -> str:
    _ensure_study_table()
    p = _ph()
    rows = _execute(
        f"SELECT id, kind, title, schedule, status FROM study_items WHERE user_id = {p} ORDER BY id DESC LIMIT 12",
        (user_id or "default",),
        fetch="all",
    )
    if not rows:
        return "Abhi koi study timetable ya DSA task saved nahi hai."
    done_cnt = sum(1 for r in rows if r["status"] == "done")
    lines = [
        f"[{r['status']}] ({r['kind']}) {r['title']}" + (f" @ {r['schedule']}" if r["schedule"] else "")
        for r in rows
    ]
    return f"Study Progress ({done_cnt}/{len(rows)} done): " + " | ".join(lines)


def log_study_progress(title_or_topic: str = "", user_id: str = "default") -> str:
    q = (title_or_topic or "").strip().lower()
    if not q:
        return "Kaunsa study topic complete mark karna hai?"
    _ensure_study_table()
    p = _ph()
    rows = _execute(
        f"SELECT id, title FROM study_items WHERE user_id = {p} AND status != 'done'",
        (user_id or "default",),
        fetch="all",
    )
    for r in rows:
        if q in r["title"].lower():
            _execute(f"UPDATE study_items SET status = 'done' WHERE id = {p}", (r["id"],))
            return f"Great! '{r['title']}' completed mark kar diya hai."
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _execute(
        f"INSERT INTO study_items (user_id, kind, title, schedule, status, created_at) VALUES ({p}, 'dsa', {p}, '', 'done', {p})",
        (user_id or "default", title_or_topic.strip(), now),
    )
    return f"Study progress logged: '{title_or_topic.strip()}' marked done."


def generate_quiz(topic: str = "") -> str:
    t = (topic or "").strip().lower()
    pool = [item for item in DSA_QUIZ_BANK if not t or t in item["topic"] or t in item["q"].lower()]
    if not pool:
        pool = DSA_QUIZ_BANK
    picked = random.choice(pool)
    return f"Quiz ({picked['topic'].upper()}): {picked['q']} (Answer: {picked['a']})"
