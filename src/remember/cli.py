"""CLI interface for remember — uses HTTP API by default, falls back to direct DB."""

from __future__ import annotations

import json

import click

from .api_client import api_health


def _use_api() -> bool:
    """Check if the HTTP API is reachable."""
    return api_health()


@click.group()
def main():
    """Search Claude Code session histories."""
    pass


def _render_results(results, mode, full, as_json):
    if as_json:
        click.echo(json.dumps([
            {
                "project": r.project,
                "session_id": r.session_id,
                "agent_id": r.agent_id,
                "chunk_index": r.chunk_index,
                "score": round(r.score, 4),
                "preview": r.preview,
                "content": r.content if full else None,
                "timestamp_start": r.timestamp_start,
                "timestamp_end": r.timestamp_end,
                "model": r.model,
                "git_branch": r.git_branch,
            }
            for r in results
        ], indent=2))
        return

    if not results:
        click.echo("No results found.", err=True)
        return

    for i, r in enumerate(results, 1):
        score_label = f"dist={r.score:.4f}" if mode == "semantic" else (
            f"sim={1-r.score:.4f}" if mode == "fuzzy" else ""
        )
        header = f"{i}. [{r.project}] {r.session_id[:8]}"
        if r.agent_id:
            header += f" ({r.agent_id[:12]})"
        if score_label:
            header += f" {score_label}"
        if r.timestamp_start:
            header += f" @ {r.timestamp_start[:19]}"

        click.echo(click.style(header, bold=True))
        text = r.content if full else r.preview
        for line in text.split("\n")[:8]:
            click.echo(f"  {line[:120]}")
        if not full and (len(r.content) > len(r.preview) or r.content.count("\n") > 8):
            click.echo(f"  ... ({len(r.content)} chars total)")
        click.echo()


@main.command()
@click.argument("query")
@click.option("--mode", "-m", type=click.Choice(["semantic", "exact", "fuzzy"]), default="semantic")
@click.option("--project", "-p", help="Filter by project name")
@click.option("--session-id", "-s", help="Filter by session ID")
@click.option("--date-from", help="Filter: earliest timestamp (ISO 8601)")
@click.option("--date-to", help="Filter: latest timestamp (ISO 8601)")
@click.option("--branch", "-b", help="Filter by git branch")
@click.option("--model", help="Filter by Claude model")
@click.option("--no-subagents", is_flag=True, help="Exclude subagent sessions")
@click.option("--limit", "-n", type=int, default=10, help="Max results")
@click.option("--threshold", "-t", type=float, default=0.3, help="Fuzzy match threshold")
@click.option("--full", "-f", is_flag=True, help="Show full content instead of preview")
@click.option("--json-output", "--json", "as_json", is_flag=True, help="Output as JSON")
@click.option("--local", is_flag=True, help="Force direct DB access instead of API")
def search(query, mode, project, session_id, date_from, date_to, branch, model,
           no_subagents, limit, threshold, full, as_json, local):
    """Search session histories."""
    filters = {
        "project": project,
        "session_id": session_id,
        "date_from": date_from,
        "date_to": date_to,
        "git_branch": branch,
        "model": model,
        "include_subagents": not no_subagents,
    }
    filters = {k: v for k, v in filters.items() if v is not None}

    if not local and _use_api():
        from .api_client import api_search
        results = api_search(query, mode=mode, limit=limit, threshold=threshold, **filters)
    else:
        from .db import ensure_schema, get_conn
        from .search import exact_search, fuzzy_search, semantic_search
        conn = get_conn()
        ensure_schema(conn)
        try:
            if mode == "semantic":
                results = semantic_search(conn, query, limit=limit, **filters)
            elif mode == "exact":
                results = exact_search(conn, query, limit=limit, **filters)
            elif mode == "fuzzy":
                results = fuzzy_search(conn, query, limit=limit, threshold=threshold, **filters)
        finally:
            conn.close()

    _render_results(results, mode, full, as_json)


@main.command()
@click.argument("project")
@click.argument("session_id")
@click.argument("chunk_index", type=int)
@click.option("--window", "-w", type=int, default=2, help="Number of surrounding chunks")
@click.option("--agent-id", default=None, help="Restrict context to a specific agent id")
@click.option("--local", is_flag=True)
def context(project, session_id, chunk_index, window, agent_id, local):
    """Get surrounding context for a search result."""
    if not local and _use_api():
        from .api_client import api_context
        results = api_context(project, session_id, chunk_index, window=window, agent_id=agent_id)
    else:
        from .db import get_conn
        from .search import get_context
        conn = get_conn()
        try:
            results = get_context(conn, project, session_id, chunk_index, window=window, agent_id=agent_id)
        finally:
            conn.close()

    for r in results:
        marker = " <<" if r.chunk_index == chunk_index else ""
        click.echo(click.style(f"--- Chunk {r.chunk_index}{marker} ---", bold=True))
        click.echo(r.content)
        click.echo()


@main.command()
@click.option("--local", is_flag=True)
def sessions(local):
    """List indexed sessions with stats."""
    if not local and _use_api():
        from .api_client import api_sessions
        stats = api_sessions()
    else:
        from .db import get_conn
        from .store import get_stats
        conn = get_conn()
        try:
            stats = get_stats(conn)
        finally:
            conn.close()

    if not stats:
        click.echo("No sessions indexed yet.", err=True)
        return

    for s in stats:
        click.echo(
            f"{s['project']}: {s['sessions']} sessions, {s['chunks']} chunks "
            f"({s['earliest'][:10] if s['earliest'] else '?'} to "
            f"{s['latest'][:10] if s['latest'] else '?'})"
        )


@main.command(name="index")
@click.option("--root", type=click.Path(exists=True), help="Session files root")
@click.option("--force", is_flag=True, help="Force re-index everything")
@click.option("--quiet", is_flag=True)
def index_cmd(root, force, quiet):
    """Run the indexer to ingest session files."""
    from pathlib import Path
    from .indexer import index_all
    root_path = Path(root) if root else None
    stats = index_all(root=root_path, force=force, verbose=not quiet)
    click.echo(json.dumps(stats, indent=2))


@main.command()
@click.option("--local", is_flag=True)
def stats(local):
    """Show indexing statistics."""
    if not local and _use_api():
        from .api_client import api_stats
        s = api_stats()
        click.echo(f"Total chunks: {s['total_chunks']}")
        click.echo(f"Projects: {s['projects']}")
        click.echo(f"Sessions: {s['sessions']}")
    else:
        from .db import get_conn
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM session_chunks")
                total = cur.fetchone()[0]
                cur.execute("SELECT count(DISTINCT project) FROM session_chunks")
                projects = cur.fetchone()[0]
                cur.execute("SELECT count(DISTINCT session_id) FROM session_chunks")
                session_count = cur.fetchone()[0]
        finally:
            conn.close()
        click.echo(f"Total chunks: {total}")
        click.echo(f"Projects: {projects}")
        click.echo(f"Sessions: {session_count}")


if __name__ == "__main__":
    main()
