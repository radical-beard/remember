"""CRUD operations for session_chunks."""

from __future__ import annotations

import json
from typing import Sequence

import psycopg

from .chunker import Chunk


def upsert_chunks(
    conn: psycopg.Connection,
    chunks: Sequence[Chunk],
    *,
    project: str,
    session_id: str,
    agent_id: str | None,
    source_file: str,
    embeddings: list[list[float]],
) -> int:
    """Upsert chunks with embeddings into the database. Returns count inserted."""
    if not chunks:
        return 0

    with conn.cursor() as cur:
        for chunk, embedding in zip(chunks, embeddings):
            cur.execute(
                """
                INSERT INTO session_chunks
                    (project, session_id, agent_id, chunk_index, content_hash,
                     content, preview, message_type, git_branch, model,
                     timestamp_start, timestamp_end, meta, embedding,
                     source_file, updated_at)
                VALUES
                    (%(project)s, %(session_id)s, %(agent_id)s, %(chunk_index)s,
                     %(content_hash)s, %(content)s, %(preview)s, %(message_type)s,
                     %(git_branch)s, %(model)s, %(timestamp_start)s,
                     %(timestamp_end)s, %(meta)s::jsonb, %(embedding)s,
                     %(source_file)s, now())
                ON CONFLICT (project, session_id, agent_id, chunk_index, content_hash)
                DO UPDATE SET
                    content = EXCLUDED.content,
                    preview = EXCLUDED.preview,
                    message_type = EXCLUDED.message_type,
                    meta = EXCLUDED.meta,
                    embedding = EXCLUDED.embedding,
                    updated_at = now()
                """,
                {
                    "project": project,
                    "session_id": session_id,
                    "agent_id": agent_id or "",
                    "chunk_index": chunk.index,
                    "content_hash": chunk.content_hash,
                    "content": chunk.content,
                    "preview": chunk.preview,
                    "message_type": chunk.message_type,
                    "git_branch": chunk.git_branch or None,
                    "model": chunk.model or None,
                    "timestamp_start": chunk.timestamp_start or None,
                    "timestamp_end": chunk.timestamp_end or None,
                    "meta": json.dumps(chunk.meta),
                    "embedding": embedding,
                    "source_file": source_file,
                },
            )
    conn.commit()
    return len(chunks)


def delete_session(
    conn: psycopg.Connection,
    project: str,
    session_id: str,
    agent_id: str | None = None,
) -> int:
    """Delete all chunks for a session (or specific agent). Returns deleted count."""
    with conn.cursor() as cur:
        if agent_id is not None:
            cur.execute(
                "DELETE FROM session_chunks WHERE project = %s AND session_id = %s AND agent_id = %s",
                (project, session_id, agent_id or ""),
            )
        else:
            cur.execute(
                "DELETE FROM session_chunks WHERE project = %s AND session_id = %s",
                (project, session_id),
            )
        deleted = cur.rowcount
    conn.commit()
    return deleted


def get_stats(conn: psycopg.Connection) -> list[dict]:
    """Get chunk counts and date ranges per project."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT project,
                   count(*) AS chunks,
                   count(DISTINCT session_id) AS sessions,
                   min(timestamp_start) AS earliest,
                   max(timestamp_end) AS latest
            FROM session_chunks
            GROUP BY project
            ORDER BY project
            """
        )
        return [
            {
                "project": row[0],
                "chunks": row[1],
                "sessions": row[2],
                "earliest": str(row[3]) if row[3] else None,
                "latest": str(row[4]) if row[4] else None,
            }
            for row in cur.fetchall()
        ]
