"""MCP server for session history search over stdio (JSON-RPC 2.0)."""

from __future__ import annotations

import json
import sys

from .api_client import api_context, api_health, api_search, api_sessions, api_stats

TOOLS = [
    {
        "name": "session_search",
        "description": (
            "Search Claude Code session histories using semantic, exact, or fuzzy matching. "
            "Returns relevant conversation excerpts from past sessions."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query — natural language for semantic, literal text for exact, approximate text for fuzzy",
                },
                "mode": {
                    "type": "string",
                    "enum": ["semantic", "exact", "fuzzy"],
                    "description": "Search mode (default: semantic)",
                    "default": "semantic",
                },
                "project": {
                    "type": "string",
                    "description": "Filter by project name (optional)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max results (default 10)",
                    "default": 10,
                },
                "date_from": {
                    "type": "string",
                    "description": "Filter: earliest date (ISO 8601, optional)",
                },
                "date_to": {
                    "type": "string",
                    "description": "Filter: latest date (ISO 8601, optional)",
                },
                "include_subagents": {
                    "type": "boolean",
                    "description": "Include subagent sessions (default true)",
                    "default": True,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "session_list",
        "description": "List indexed sessions with chunk counts and date ranges per project.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "session_context",
        "description": (
            "Get surrounding conversation context for a search result. "
            "Provide the project, session_id, and chunk_index from a search result."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "session_id": {"type": "string"},
                "chunk_index": {"type": "integer"},
                "window": {
                    "type": "integer",
                    "description": "Number of surrounding chunks (default 2)",
                    "default": 2,
                },
            },
            "required": ["project", "session_id", "chunk_index"],
        },
    },
]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def _format_results(results, mode: str) -> str:
    if not results:
        return "No results found."

    lines = [f"Found {len(results)} results:\n"]
    for i, r in enumerate(results, 1):
        score_label = ""
        if mode == "semantic":
            score_label = f" (distance: {r.score:.4f})"
        elif mode == "fuzzy":
            score_label = f" (similarity: {1-r.score:.4f})"

        ts = f" @ {r.timestamp_start[:19]}" if r.timestamp_start else ""
        agent = f" agent:{r.agent_id[:12]}" if r.agent_id else ""

        lines.append(
            f"**{i}. [{r.project}] {r.session_id[:8]}{agent}{score_label}{ts}**"
        )
        lines.append(r.content)
        lines.append("")

    return "\n".join(lines)


def handle_session_search(args):
    query = args["query"]
    mode = args.get("mode", "semantic")
    limit = args.get("limit", 10)

    kwargs = {}
    for key in ("project", "date_from", "date_to"):
        if key in args and args[key]:
            kwargs[key] = args[key]
    if "include_subagents" in args:
        kwargs["include_subagents"] = args["include_subagents"]

    results = api_search(query, mode=mode, limit=limit, **kwargs)
    return _format_results(results, mode)


def handle_session_list(_args):
    stats = api_sessions()

    if not stats:
        return "No sessions indexed yet."

    lines = ["Indexed sessions:\n"]
    for s in stats:
        lines.append(
            f"- **{s['project']}**: {s['sessions']} sessions, {s['chunks']} chunks "
            f"({s['earliest'][:10] if s['earliest'] else '?'} to "
            f"{s['latest'][:10] if s['latest'] else '?'})"
        )
    return "\n".join(lines)


def handle_session_context(args):
    results = api_context(
        args["project"],
        args["session_id"],
        args["chunk_index"],
        window=args.get("window", 2),
    )

    if not results:
        return "No context found for the given chunk."

    lines = []
    for r in results:
        marker = " <<<" if r.chunk_index == args["chunk_index"] else ""
        lines.append(f"--- Chunk {r.chunk_index}{marker} ---")
        lines.append(r.content)
        lines.append("")
    return "\n".join(lines)


TOOL_HANDLERS = {
    "session_search": handle_session_search,
    "session_list": handle_session_list,
    "session_context": handle_session_context,
}


def handle_request(msg):
    method = msg.get("method", "")
    msg_id = msg.get("id")
    params = msg.get("params", {})

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "remember", "version": "0.1.0"},
            },
        }

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": TOOLS},
        }

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments", {})
        handler = TOOL_HANDLERS.get(tool_name)
        if not handler:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"Unknown tool: {tool_name}"}],
                    "isError": True,
                },
            }
        try:
            result = handler(tool_args)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": result}],
                },
            }
        except Exception as e:
            log(f"Error in {tool_name}: {e}")
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {e}"}],
                    "isError": True,
                },
            }

    if method.startswith("notifications/"):
        return None

    if msg_id is not None:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    return None


def main():
    log("remember MCP server starting")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            log(f"Invalid JSON: {line[:200]}")
            continue

        response = handle_request(msg)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
