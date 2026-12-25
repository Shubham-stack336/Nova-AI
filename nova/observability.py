from datetime import datetime
import json
import os
from pathlib import Path
import threading
import time

TRACE_FILE = Path("nova_traces.jsonl")
_trace_lock = threading.Lock()

# Optional Langfuse integration when keys are configured
_langfuse = None
if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
    try:
        from langfuse import Langfuse
        _langfuse = Langfuse()
    except Exception:
        _langfuse = None


def log_trace(
    event: str,
    query: str,
    route: str,
    latency_ms: float,
    model: str = "",
    tokens_est: int = 0,
    retrieved_count: int = 0,
    status: str = "ok",
) -> None:
    """Append structured JSONL trace and forward to Langfuse if enabled."""
    record = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "event": event,
        "query": query[:200],
        "route": route,
        "latency_ms": round(latency_ms, 2),
        "model": model,
        "tokens_est": tokens_est,
        "retrieved_count": retrieved_count,
        "status": status,
    }
    with _trace_lock:
        with TRACE_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    if _langfuse is not None:
        try:
            _langfuse.trace(name=event, input={"query": query, "route": route}, metadata=record)
        except Exception:
            pass


def get_metrics_summary(limit: int = 200) -> dict:
    """Compute latency percentiles (p50/p95) and request counts from recent traces."""
    if not TRACE_FILE.exists():
        return {"total_requests": 0, "p50_ms": 0.0, "p95_ms": 0.0, "avg_tokens_est": 0.0}

    lines = TRACE_FILE.read_text(encoding="utf-8").splitlines()[-limit:]
    latencies: list[float] = []
    tokens: list[int] = []
    for line in lines:
        try:
            row = json.loads(line)
            latencies.append(float(row.get("latency_ms", 0.0)))
            tokens.append(int(row.get("tokens_est", 0)))
        except Exception:
            continue

    if not latencies:
        return {"total_requests": 0, "p50_ms": 0.0, "p95_ms": 0.0, "avg_tokens_est": 0.0}

    latencies.sort()
    p50 = latencies[int(0.50 * (len(latencies) - 1))]
    p95 = latencies[int(0.95 * (len(latencies) - 1))]
    avg_tok = sum(tokens) / len(tokens)
    return {
        "total_requests": len(latencies),
        "p50_ms": round(p50, 2),
        "p95_ms": round(p95, 2),
        "avg_tokens_est": round(avg_tok, 1),
        "langfuse_enabled": _langfuse is not None,
    }
