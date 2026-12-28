"""Live web search and local document Q&A (RAG) for Nova."""
import html
from io import BytesIO
import json
from pathlib import Path
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from nova.logger import nova_log
from nova.memory import hybrid_rank_documents

TEXT_EXTS = {".txt", ".md", ".py", ".js", ".ts", ".html", ".css", ".json", ".csv", ".log"}


def _clean_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def web_search(query: str = "") -> str:
    """Search the web for live information using weather, DDG, Wikipedia, and Google News RSS."""
    q = (query or "").strip()
    if not q:
        return "Web par kya search karna hai?"

    snippets: list[str] = []
    ql = q.lower()

    # 0. Live weather via wttr.in when user asks about weather/temperature
    if any(w in ql for w in ("weather", "temperature", "mausam", "forecast", "rain")):
        try:
            loc = re.sub(r"\b(weather|temperature|mausam|forecast|today|aaj|ka|ki|ke|in|at|of|the|what|is|how)\b", " ", ql)
            loc = re.sub(r"\s+", " ", loc).strip() or "Delhi"
            url = f"https://wttr.in/{urllib.parse.quote(loc)}?format=3"
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                line = resp.read().decode("utf-8", errors="ignore").strip()
            if line and "<html" not in line.lower():
                snippets.append(line)
        except Exception as e:
            nova_log.warning(f"wttr.in weather lookup failed: {e}")

    # 1. DuckDuckGo Instant Answer JSON API (short timeout to avoid blocking voice loop)
    if not snippets:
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

    # 2. Google News RSS (reliable for notices, news, current events)
    if not snippets:
        try:
            url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
                {"q": q, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 NovaAI/1.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            for item in root.findall("./channel/item")[:3]:
                title = (item.findtext("title") or "").strip()
                if title:
                    snippets.append(title)
        except Exception as e:
            nova_log.warning(f"Google News RSS search failed: {e}")

    # 3. Wikipedia OpenSearch fallback for factual queries
    if not snippets:
        try:
            url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "opensearch", "search": q, "limit": 3, "format": "json"}
            )
            req = urllib.request.Request(url, headers={"User-Agent": "NovaAI/1.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                wiki_data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            if isinstance(wiki_data, list) and len(wiki_data) >= 3:
                titles = wiki_data[1] or []
                descs = wiki_data[2] or []
                for t, d in zip(titles, descs):
                    entry = f"{t}: {d}".strip(": ") if d else str(t)
                    if entry:
                        snippets.append(entry)
        except Exception as e:
            nova_log.warning(f"Wikipedia search failed: {e}")

    # 4. DuckDuckGo HTML lite fallback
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
