"""Manifest-based incremental indexing tracker."""

from __future__ import annotations

import json
from pathlib import Path

from .config import MANIFEST_ROOT


def _manifest_key(project: str, session_id: str, agent_id: str | None) -> str:
    parts = ["session", project, session_id]
    if agent_id:
        parts.append(agent_id)
    return "__".join(parts)


def manifest_path(project: str, session_id: str, agent_id: str | None) -> Path:
    key = _manifest_key(project, session_id, agent_id)
    return MANIFEST_ROOT / f"{key}.json"


def load_manifest(project: str, session_id: str, agent_id: str | None) -> dict:
    path = manifest_path(project, session_id, agent_id)
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_manifest(
    project: str,
    session_id: str,
    agent_id: str | None,
    data: dict,
) -> None:
    path = manifest_path(project, session_id, agent_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def needs_indexing(
    project: str,
    session_id: str,
    agent_id: str | None,
    file_path: Path,
) -> tuple[bool, int]:
    """Check if a session file needs (re)indexing.

    Returns (needs_update, line_offset_to_start_from).
    """
    manifest = load_manifest(project, session_id, agent_id)
    if not manifest:
        return True, 0

    stat = file_path.stat()
    prev_size = manifest.get("file_size", 0)
    prev_mtime = manifest.get("file_mtime", 0)

    if stat.st_size == prev_size and int(stat.st_mtime) == prev_mtime:
        return False, 0

    if stat.st_size < prev_size:
        return True, 0

    # File has changed — start from where we left off
    return True, manifest.get("last_line_count", 0)
