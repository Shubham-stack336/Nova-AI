"""Minimal Model Context Protocol (MCP) stdio JSON-RPC 2.0 server for Nova AI."""
import json
import sys
from nova.actions import get_system_info, save_note
from nova.memory import init_db, list_notes, list_reminders, search_memory

TOOLS = [
    {
        "name": "nova_search_memory",
        "description": "Hybrid BM25 + Cosine RRF search across Nova's saved notes and conversation history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "nova_save_note",
        "description": "Save a persistent note to Nova's SQLite memory.",
        "inputSchema": {
            "type": "object",
            "properties": {"content": {"type": "string"}},
            "required": ["content"],
        },
    },
    {
        "name": "nova_get_reminders",
        "description": "List saved reminders from Nova's memory.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "nova_system_info",
        "description": "Get local Windows PC RAM, disk, and battery status.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

RESOURCES = [
    {
        "uri": "nova://memory/notes",
        "name": "Nova Saved Notes",
        "mimeType": "application/json",
    }
]


def _handle_request(req: dict) -> dict | None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "nova-ai-mcp", "version": "1.0.0"},
                "capabilities": {"tools": {}, "resources": {}},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": RESOURCES}}
    if method == "resources/read" and params.get("uri") == "nova://memory/notes":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "contents": [
                    {
                        "uri": "nova://memory/notes",
                        "mimeType": "application/json",
                        "text": json.dumps(list_notes(limit=20)),
                    }
                ]
            },
        }
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "nova_search_memory":
            out = json.dumps(search_memory(args.get("query", ""), int(args.get("limit", 5))))
        elif name == "nova_save_note":
            out = save_note(args.get("content", ""))
        elif name == "nova_get_reminders":
            out = json.dumps(list_reminders(limit=10))
        elif name == "nova_system_info":
            out = get_system_info()
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": out}]},
        }

    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> None:
    init_db()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            resp = _handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
        except Exception as e:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(e)}}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    serve_stdio()
