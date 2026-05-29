"""HTTP client for the remember API server — used by CLI and MCP on the laptop."""

from __future__ import annotations

from dataclasses import dataclass

import requests

from .config import REMEMBER_API_URL
from .search import SearchResult


def _to_result(d: dict) -> SearchResult:
    return SearchResult(
        project=d["project"],
        session_id=d["session_id"],
        agent_id=d.get("agent_id"),
        chunk_index=d["chunk_index"],
        content=d["content"],
        preview=d["preview"],
        message_type=d["message_type"],
        model=d.get("model"),
        git_branch=d.get("git_branch"),
        timestamp_start=d.get("timestamp_start"),
        timestamp_end=d.get("timestamp_end"),
        score=d.get("score", 0.0),
    )


def api_search(
    query: str,
    *,
    mode: str = "semantic",
    limit: int = 10,
    project: str | None = None,
    session_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    git_branch: str | None = None,
    model: str | None = None,
    include_subagents: bool = True,
    threshold: float = 0.3,
) -> list[SearchResult]:
    body: dict = {"query": query, "mode": mode, "limit": limit}
    if project:
        body["project"] = project
    if session_id:
        body["session_id"] = session_id
    if date_from:
        body["date_from"] = date_from
    if date_to:
        body["date_to"] = date_to
    if git_branch:
        body["git_branch"] = git_branch
    if model:
        body["model"] = model
    if not include_subagents:
        body["include_subagents"] = False
    if mode == "fuzzy":
        body["threshold"] = threshold

    resp = requests.post(f"{REMEMBER_API_URL}/search", json=body, timeout=30)
    resp.raise_for_status()
    return [_to_result(r) for r in resp.json()["results"]]


def api_context(
    project: str,
    session_id: str,
    chunk_index: int,
    *,
    window: int = 2,
    agent_id: str | None = None,
) -> list[SearchResult]:
    body = {"project": project, "session_id": session_id, "chunk_index": chunk_index, "window": window}
    if agent_id is not None:
        body["agent_id"] = agent_id
    resp = requests.post(
        f"{REMEMBER_API_URL}/context",
        json=body,
        timeout=30,
    )
    resp.raise_for_status()
    return [_to_result(r) for r in resp.json()["chunks"]]


def api_sessions() -> list[dict]:
    resp = requests.get(f"{REMEMBER_API_URL}/sessions", timeout=10)
    resp.raise_for_status()
    return resp.json()["projects"]


def api_stats() -> dict:
    resp = requests.get(f"{REMEMBER_API_URL}/stats", timeout=10)
    resp.raise_for_status()
    return resp.json()


def api_health() -> bool:
    try:
        resp = requests.get(f"{REMEMBER_API_URL}/health", timeout=5)
        return resp.status_code == 200
    except Exception:
        return False


def api_embed(texts: list[str], model: str | None = None) -> list[list[float]]:
    body: dict = {"input": texts}
    if model:
        body["model"] = model
    resp = requests.post(f"{REMEMBER_API_URL}/embed", json=body, timeout=120)
    resp.raise_for_status()
    return resp.json()["embeddings"]
