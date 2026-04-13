"""Parse Claude Code session JSONL files into structured messages."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator


@dataclass
class Message:
    uuid: str
    parent_uuid: str | None
    type: str  # "user" or "assistant"
    text: str  # extracted plain text
    tool_names: list[str] = field(default_factory=list)
    timestamp: str = ""
    session_id: str = ""
    model: str = ""
    git_branch: str = ""
    cwd: str = ""
    is_sidechain: bool = False
    is_meta: bool = False  # local commands, slash commands


def _extract_user_text(content) -> str:
    """Extract readable text from user message content."""
    if isinstance(content, str):
        # Skip meta messages (local commands, slash commands)
        if content.startswith("<local-command"):
            return ""
        if content.startswith("<command-name>"):
            return ""
        if content.startswith("<local-command-stdout>"):
            return ""
        if content.startswith("<local-command-caveat>"):
            return ""
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                btype = block.get("type", "")
                if btype == "text":
                    parts.append(block["text"])
                elif btype == "tool_result":
                    # Tool results from subagent returns — extract text
                    sub = block.get("content", [])
                    if isinstance(sub, str):
                        parts.append(sub)
                    elif isinstance(sub, list):
                        for item in sub:
                            if isinstance(item, dict) and item.get("type") == "text":
                                parts.append(item["text"])
        return "\n".join(parts)
    return ""


def _extract_assistant_content(content) -> tuple[str, list[str]]:
    """Extract text and tool names from assistant message content.

    Returns (text, tool_names). Excludes thinking blocks and tool input/output.
    """
    if not isinstance(content, list):
        return str(content) if content else "", []

    text_parts = []
    tool_names = []
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type", "")
        if btype == "text":
            text_parts.append(block.get("text", ""))
        elif btype == "tool_use":
            name = block.get("name", "")
            if name:
                tool_names.append(name)
        # Skip: thinking, tool_result, etc.

    return "\n".join(text_parts), tool_names


def parse_jsonl(path: Path, offset: int = 0) -> Iterator[Message]:
    """Parse a session JSONL file into Message objects.

    Args:
        path: Path to the .jsonl file.
        offset: Line offset to start reading from (for incremental ingestion).

    Yields:
        Message objects for user and assistant messages with extractable text.
    """
    with open(path, "r", encoding="utf-8") as f:
        for line_num, line in enumerate(f):
            if line_num < offset:
                continue
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            msg_type = obj.get("type", "")

            # Skip non-message types
            if msg_type not in ("user", "assistant"):
                continue

            message = obj.get("message", {})
            content = message.get("content", "")
            uuid = obj.get("uuid", "")
            parent_uuid = obj.get("parentUuid")
            is_meta = obj.get("isMeta", False)
            is_sidechain = obj.get("isSidechain", False)

            if msg_type == "user":
                text = _extract_user_text(content)
                if not text or is_meta:
                    continue
                yield Message(
                    uuid=uuid,
                    parent_uuid=parent_uuid,
                    type="user",
                    text=text,
                    timestamp=obj.get("timestamp", ""),
                    session_id=obj.get("sessionId", ""),
                    git_branch=obj.get("gitBranch", ""),
                    cwd=obj.get("cwd", ""),
                    is_sidechain=is_sidechain,
                    is_meta=is_meta,
                )

            elif msg_type == "assistant":
                text, tool_names = _extract_assistant_content(content)
                if not text and not tool_names:
                    continue
                yield Message(
                    uuid=uuid,
                    parent_uuid=parent_uuid,
                    type="assistant",
                    text=text,
                    tool_names=tool_names,
                    timestamp=obj.get("timestamp", ""),
                    session_id=obj.get("sessionId", message.get("id", "")),
                    model=message.get("model", ""),
                    git_branch=obj.get("gitBranch", ""),
                    cwd=obj.get("cwd", ""),
                    is_sidechain=is_sidechain,
                )


def _derive_project_name(dir_name: str) -> str:
    """Derive a project name from an encoded session directory name.

    Claude Code encodes working directory paths as directory names:
      /Users/jaaaacob/workplace/crucible-cli
      → -Users-jaaaacob-workplace-crucible-cli

    We strip the "-Users-{user}-" prefix, then skip known intermediate
    directory names, and join the remaining segments with "-" to recover
    hyphenated project names like "crucible-cli".
    """
    parts = dir_name.lstrip("-").split("-")

    # Expected: ['Users', '{user}', ...path segments...]
    if len(parts) < 3 or parts[0] != "Users":
        return dir_name

    path_parts = parts[2:]  # everything after "Users-{user}-"

    INTERMEDIATE_DIRS = {
        "Documents", "Desktop", "Downloads",
        "GameDev", "workplace", "orca", "projects",
    }

    while len(path_parts) > 1 and path_parts[0] in INTERMEDIATE_DIRS:
        path_parts.pop(0)

    return "-".join(path_parts) if path_parts else dir_name


def find_session_files(root: Path) -> Iterator[tuple[str, str, str | None, Path]]:
    """Find all session JSONL files under a projects root.

    Yields:
        (project_name, session_id, agent_id, path) tuples.
    """
    if not root.is_dir():
        return

    for project_dir in sorted(root.iterdir()):
        if not project_dir.is_dir() or project_dir.name.startswith("."):
            continue

        project_name = _derive_project_name(project_dir.name)

        # Main session files (UUIDs)
        for jsonl in sorted(project_dir.glob("*.jsonl")):
            session_id = jsonl.stem
            yield project_name, session_id, None, jsonl

        # Subagent session files
        subagents_dir = project_dir / "subagents"
        if subagents_dir.is_dir():
            for jsonl in sorted(subagents_dir.glob("*.jsonl")):
                # e.g. agent-a45626fbff4397aad.jsonl
                agent_id = jsonl.stem
                # Subagents belong to the most recent session in the project
                session_id = _latest_session_id(project_dir)
                yield project_name, session_id, agent_id, jsonl

        # Session-specific subagents
        for session_dir in sorted(project_dir.iterdir()):
            if not session_dir.is_dir():
                continue
            sub_dir = session_dir / "subagents"
            if sub_dir.is_dir():
                for jsonl in sorted(sub_dir.glob("*.jsonl")):
                    agent_id = jsonl.stem
                    session_id = session_dir.name
                    yield project_name, session_id, agent_id, jsonl


def _latest_session_id(project_dir: Path) -> str:
    """Get the most recent session ID in a project directory."""
    sessions = sorted(project_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    if sessions:
        return sessions[-1].stem
    return "unknown"
