"""Live web search and local document Q&A (RAG) for Nova."""
import html
from io import BytesIO
import json
from pathlib import Path
import re
import urllib.parse
import urllib.request
from nova.logger import nova_log
from nova.memory import hybrid_rank_documents

TEXT_EXTS = {".txt", ".md", ".py", ".js", ".ts", ".html", ".css", ".json", ".csv", ".log"}


def _clean_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def web_search(query: str = "") -> str:
    """Search the web for live information using DuckDuckGo without extra dependencies."""
    q = (query or "").strip()
    if not q:
        return "Web par kya search karna hai?"

    snippets: list[str] = []
    # 1. DuckDuckGo Instant Answer JSON API (short timeout to avoid blocking voice loop)
    try:
        url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode(
            {"q": q, "format": "json", "no_html": "1", "skip_disambig": "1"}
        )
        req = urllib.request.Request(url, headers={"User-Agent": "NovaAI/1.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if data.get("AbstractText"):
            snippets.append(data["AbstractText"])
        elif data.get("Answer"):
            snippets.append(str(data["Answer"]))
        for topic in data.get("RelatedTopics", [])[:3]:
            if isinstance(topic, dict) and topic.get("Text"):
                snippets.append(topic["Text"])
    except Exception as e:
        nova_log.warning(f"DDG instant answer failed: {e}")

    # 2. Fallback to DuckDuckGo HTML lite snippets if instant answer was empty
    if not snippets:
        try:
            url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": q})
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 NovaAI/1.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            matches = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', body, re.S)
            for m in matches[:4]:
                cleaned = _clean_html(m)
                if cleaned:
                    snippets.append(cleaned)
        except Exception as e:
            nova_log.warning(f"DDG HTML search failed: {e}")

    if not snippets:
        return f"'{q}' ke liye abhi live web results nahi mil paaye."
    return "Web search results: " + " | ".join(snippets[:3])


def _read_doc_chunks(root: Path, chunk_size: int = 500) -> list[str]:
    chunks: list[str] = []
    if not root.exists():
        return chunks
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        text = ""
        if ext in TEXT_EXTS:
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
        elif ext == ".pdf":
            try:
                from pypdf import PdfReader
                reader = PdfReader(str(path))
                text = "\n".join(page.extract_text() or "" for page in reader.pages)
            except Exception:
                continue
        else:
            continue

        cleaned = re.sub(r"\s+", " ", text).strip()
        if not cleaned:
            continue
        for i in range(0, min(len(cleaned), 15000), chunk_size):
            part = cleaned[i : i + chunk_size].strip()
            if part:
                chunks.append(f"[{path.name}] {part}")
    return chunks


def query_docs(query: str = "", folder: str = "workspace") -> str:
    """Search local files in workspace/ (or docs/) and return the most relevant excerpts."""
    q = (query or "").strip()
    if not q:
        return "Documents mein kya dhoondhna hai?"

    roots = [Path(folder or "workspace")]
    if Path("docs").exists() and Path("docs") not in roots:
        roots.append(Path("docs"))

    all_chunks: list[str] = []
    for root in roots:
        all_chunks.extend(_read_doc_chunks(root))

    if not all_chunks:
        return "workspace/ ya docs/ folder mein koi readable document nahi mila."

    ranked = hybrid_rank_documents(q, all_chunks, top_k=3)
    if not ranked:
        return f"Documents mein '{q}' se related koi match nahi mila."
    excerpts = [doc for doc, _ in ranked]
    sources = []
    for doc in excerpts:
        if doc.startswith("[") and "]" in doc:
            src = doc[1 : doc.index("]")]
            if src not in sources:
                sources.append(src)
    src_line = f"Sources: {', '.join(sources)}" if sources else ""
    return "Relevant document excerpts:\n" + "\n".join(excerpts) + (f"\n{src_line}" if src_line else "")


def extract_uploaded_text(filename: str, raw_bytes: bytes, max_chars: int = 8000) -> str:
    """Extract clean text from an uploaded PDF or text/code file."""
    ext = Path(filename or "doc.txt").suffix.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(BytesIO(raw_bytes))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as e:
            raise ValueError(f"PDF read error: {e}") from e
    else:
        text = raw_bytes.decode("utf-8", errors="ignore")
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned[:max_chars]
