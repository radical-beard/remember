"""Main ingestion pipeline: parse, chunk, embed, store."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from .chunker import chunk_exchanges, group_exchanges
from .config import CLAUDE_PROJECTS, SESSIONS_ROOT
from .db import ensure_schema, get_conn
from .embedder import embed_texts
from .manifest import load_manifest, needs_indexing, save_manifest
from .parser import find_session_files, parse_jsonl
from .store import delete_session, upsert_chunks


def index_session(
    project: str,
    session_id: str,
    agent_id: str | None,
    file_path: Path,
    *,
    conn=None,
    force: bool = False,
) -> dict:
    """Index a single session file. Returns stats dict."""
    should_index, line_offset = needs_indexing(project, session_id, agent_id, file_path)
    prev_manifest = load_manifest(project, session_id, agent_id)

    if not should_index and not force:
        return {"status": "skipped", "reason": "unchanged"}

    if force:
        line_offset = 0

    full_reindex = line_offset == 0

    # Parse messages from the file
    messages = list(parse_jsonl(file_path, offset=line_offset))
    if not messages:
        if full_reindex and prev_manifest:
            own_conn = conn is None
            if own_conn:
                conn = get_conn()
                ensure_schema(conn)
            try:
                delete_session(conn, project, session_id, agent_id)
            finally:
                if own_conn:
                    conn.close()
            _save_index_manifest(project, session_id, agent_id, file_path, chunks_indexed=0)
        return {"status": "skipped", "reason": "no_messages"}

    # Group into exchanges and chunk
    exchanges = group_exchanges(messages)
    chunks = chunk_exchanges(exchanges)
    if not chunks:
        if full_reindex and prev_manifest:
            own_conn = conn is None
            if own_conn:
                conn = get_conn()
                ensure_schema(conn)
            try:
                delete_session(conn, project, session_id, agent_id)
            finally:
                if own_conn:
                    conn.close()
            _save_index_manifest(project, session_id, agent_id, file_path, chunks_indexed=0)
        return {"status": "skipped", "reason": "no_chunks"}

    # Adjust chunk indexes for incremental mode
    if line_offset > 0:
        base_index = prev_manifest.get("chunks_indexed", 0)
        for chunk in chunks:
            chunk.index += base_index

    # Embed all chunks
    texts = [c.content for c in chunks]
    embeddings = embed_texts(texts)

    # Upsert into DB
    own_conn = conn is None
    if own_conn:
        conn = get_conn()
        ensure_schema(conn)

    try:
        if full_reindex and prev_manifest:
            delete_session(conn, project, session_id, agent_id)

        source_file = str(file_path.relative_to(file_path.parent.parent.parent))
        inserted = upsert_chunks(
            conn,
            chunks,
            project=project,
            session_id=session_id,
            agent_id=agent_id,
            source_file=source_file,
            embeddings=embeddings,
        )
    finally:
        if own_conn:
            conn.close()

    # Update manifest
    chunks_indexed = (
        prev_manifest.get("chunks_indexed", 0) + len(chunks)
        if line_offset > 0
        else len(chunks)
    )
    _save_index_manifest(project, session_id, agent_id, file_path, chunks_indexed=chunks_indexed)

    return {
        "status": "indexed",
        "messages_parsed": len(messages),
        "exchanges": len(exchanges),
        "chunks": len(chunks),
        "inserted": inserted,
    }


def _save_index_manifest(
    project: str,
    session_id: str,
    agent_id: str | None,
    file_path: Path,
    *,
    chunks_indexed: int,
) -> None:
    stat = file_path.stat()
    with file_path.open("r", encoding="utf-8", errors="replace") as fh:
        line_count = sum(1 for _ in fh)
    save_manifest(project, session_id, agent_id, {
        "source_file": str(file_path),
        "file_size": stat.st_size,
        "file_mtime": int(stat.st_mtime),
        "last_line_count": line_count,
        "chunks_indexed": chunks_indexed,
        "last_indexed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })


def index_all(
    root: Path | None = None,
    *,
    force: bool = False,
    verbose: bool = True,
) -> dict:
    """Index all session files under the projects root."""
    if root is None:
        # Try syncthing mirror first, fall back to local
        root = SESSIONS_ROOT if SESSIONS_ROOT.is_dir() else CLAUDE_PROJECTS

    conn = get_conn()
    ensure_schema(conn)

    total_stats = {
        "files_scanned": 0,
        "files_indexed": 0,
        "files_skipped": 0,
        "total_chunks": 0,
        "errors": 0,
    }

    try:
        for project, session_id, agent_id, file_path in find_session_files(root):
            total_stats["files_scanned"] += 1
            label = f"{project}/{session_id[:8]}"
            if agent_id:
                label += f"/{agent_id[:12]}"

            try:
                result = index_session(
                    project, session_id, agent_id, file_path,
                    conn=conn, force=force,
                )
                if result["status"] == "indexed":
                    total_stats["files_indexed"] += 1
                    total_stats["total_chunks"] += result["chunks"]
                    if verbose:
                        print(
                            f"  indexed {label}: {result['chunks']} chunks "
                            f"({result['messages_parsed']} messages)",
                            file=sys.stderr,
                        )
                else:
                    total_stats["files_skipped"] += 1
            except Exception as e:
                total_stats["errors"] += 1
                if verbose:
                    print(f"  ERROR {label}: {e}", file=sys.stderr)
    finally:
        conn.close()

    return total_stats


def main():
    """CLI entry point for the indexer."""
    import argparse

    parser = argparse.ArgumentParser(description="Index Claude Code session histories")
    parser.add_argument("--root", type=Path, help="Session files root directory")
    parser.add_argument("--force", action="store_true", help="Force re-index everything")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    print("Starting session indexing...", file=sys.stderr)
    stats = index_all(root=args.root, force=args.force, verbose=not args.quiet)
    print(f"\nDone: scanned={stats['files_scanned']}, "
          f"indexed={stats['files_indexed']}, "
          f"skipped={stats['files_skipped']}, "
          f"chunks={stats['total_chunks']}, "
          f"errors={stats['errors']}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
