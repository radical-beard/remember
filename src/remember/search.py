"""Search session chunks: semantic, exact, and fuzzy."""

from __future__ import annotations

from dataclasses import dataclass

import psycopg

from .embedder import embed_texts


@dataclass
class SearchResult:
    project: str
    session_id: str
    agent_id: str | None
    chunk_index: int
    content: str
    preview: str
    message_type: str
    model: str | None
    git_branch: str | None
    timestamp_start: str | None
    timestamp_end: str | None
    score: float  # distance for semantic, 1-similarity for fuzzy, 0 for exact


def _build_filters(
    *,
    project: str | None = None,
    session_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    git_branch: str | None = None,
    model: str | None = None,
    include_subagents: bool = True,
) -> tuple[str, list]:
    """Build WHERE clause fragments and params for common filters."""
    clauses = []
    params: list = []

    if project:
        clauses.append("project = %s")
        params.append(project)
    if session_id:
        clauses.append("session_id = %s")
        params.append(session_id)
    if date_from:
        clauses.append("timestamp_start >= %s")
        params.append(date_from)
    if date_to:
        clauses.append("timestamp_end <= %s")
        params.append(date_to)
    if git_branch:
        clauses.append("git_branch = %s")
        params.append(git_branch)
    if model:
        clauses.append("model = %s")
        params.append(model)
    if not include_subagents:
        clauses.append("agent_id = ''")

    return (" AND ".join(clauses), params) if clauses else ("", [])


def _row_to_result(row, score: float) -> SearchResult:
    return SearchResult(
        project=row[0],
        session_id=row[1],
        agent_id=row[2] or None,
        chunk_index=row[3],
        content=row[4],
        preview=row[5],
        message_type=row[6],
        model=row[7],
        git_branch=row[8],
        timestamp_start=str(row[9]) if row[9] else None,
        timestamp_end=str(row[10]) if row[10] else None,
        score=score,
    )


_SELECT_COLS = """
    project, session_id, agent_id, chunk_index,
    content, preview, message_type, model, git_branch,
    timestamp_start, timestamp_end
"""


def semantic_search(
    conn: psycopg.Connection,
    query: str,
    *,
    limit: int = 10,
    **filters,
) -> list[SearchResult]:
    """Search using vector similarity."""
    vector = [float(x) for x in embed_texts([query])[0]]

    where, params = _build_filters(**filters)
    where_clause = f"WHERE {where}" if where else ""

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_SELECT_COLS},
                   embedding <=> %s::vector AS distance
            FROM session_chunks
            {where_clause}
            ORDER BY embedding <=> %s::vector ASC
            LIMIT %s
            """,
            [vector] + params + [vector, limit],
        )
        return [_row_to_result(row, row[11]) for row in cur.fetchall()]


def exact_search(
    conn: psycopg.Connection,
    query: str,
    *,
    limit: int = 20,
    **filters,
) -> list[SearchResult]:
    """Search for exact substring matches (case-insensitive)."""
    where, params = _build_filters(**filters)
    match_clause = "content ILIKE %s"
    match_param = f"%{query}%"

    if where:
        full_where = f"WHERE {match_clause} AND {where}"
    else:
        full_where = f"WHERE {match_clause}"

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_SELECT_COLS}
            FROM session_chunks
            {full_where}
            ORDER BY timestamp_start DESC
            LIMIT %s
            """,
            [match_param] + params + [limit],
        )
        return [_row_to_result(row, 0.0) for row in cur.fetchall()]


def fuzzy_search(
    conn: psycopg.Connection,
    query: str,
    *,
    limit: int = 10,
    threshold: float = 0.3,
    **filters,
) -> list[SearchResult]:
    """Search using trigram similarity (fuzzy matching)."""
    where, params = _build_filters(**filters)
    match_clause = "word_similarity(%s, content) > %s"

    if where:
        full_where = f"WHERE {match_clause} AND {where}"
    else:
        full_where = f"WHERE {match_clause}"

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_SELECT_COLS},
                   word_similarity(%s, content) AS sim
            FROM session_chunks
            {full_where}
            ORDER BY word_similarity(%s, content) DESC
            LIMIT %s
            """,
            [query, query, threshold] + params + [query, limit],
        )
        return [_row_to_result(row, 1.0 - row[11]) for row in cur.fetchall()]


def get_context(
    conn: psycopg.Connection,
    project: str,
    session_id: str,
    chunk_index: int,
    *,
    window: int = 2,
    agent_id: str | None = None,
) -> list[SearchResult]:
    """Get surrounding chunks for context."""
    agent_filter = ""
    params: list = [project, session_id, chunk_index - window, chunk_index + window]
    if agent_id is not None:
        agent_filter = "AND agent_id = %s"
        params.append(agent_id or "")

    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_SELECT_COLS}
            FROM session_chunks
            WHERE project = %s AND session_id = %s
              AND chunk_index BETWEEN %s AND %s
              {agent_filter}
            ORDER BY chunk_index ASC
            """,
            params,
        )
        return [_row_to_result(row, 0.0) for row in cur.fetchall()]
