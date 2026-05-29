"""HTTP API server exposing embeddings, vector DB, and session search over Tailscale.

Run on the mac-mini, binds to 0.0.0.0:7843 (reachable via Tailscale).

Endpoints:
    POST /embed                    — Generic embeddings (proxies to Ollama)
    POST /vector/<table>/query     — Semantic vector search on any table
    POST /vector/<table>/upsert    — Insert/update rows with embeddings
    DELETE /vector/<table>/delete   — Delete rows by filter
    GET  /vector/<table>/schema    — Get table column info
    GET  /vector                   — List all tables with embedding columns
    POST /search                   — Session history search (semantic/exact/fuzzy)
    GET  /sessions                 — List indexed sessions
    POST /context                  — Get surrounding context for a search result
    GET  /stats                    — Indexing statistics
    GET  /health                   — Health check
"""

from __future__ import annotations

import json
import logging

from flask import Flask, jsonify, request

from .db import ensure_schema, get_conn
from .embedder import embed_texts
from .search import exact_search, fuzzy_search, get_context, semantic_search
from .store import get_stats

log = logging.getLogger(__name__)

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Generic embeddings endpoint
# ---------------------------------------------------------------------------

@app.route("/embed", methods=["POST"])
def embed():
    """Embed text(s) via Ollama.

    Request body:
        {"input": "text" | ["text1", "text2", ...], "model": "optional-model-name"}

    Response:
        {"embeddings": [[0.1, ...], ...], "model": "...", "count": N}
    """
    data = request.get_json(force=True)
    inp = data.get("input")
    if inp is None:
        return jsonify({"error": "missing 'input' field"}), 400

    if isinstance(inp, str):
        inp = [inp]
    if not isinstance(inp, list) or not inp:
        return jsonify({"error": "'input' must be a string or list of strings"}), 400

    model = data.get("model")
    kwargs = {}
    if model:
        kwargs["model"] = model

    try:
        embeddings = embed_texts(inp, **kwargs)
    except Exception as e:
        log.exception("Embedding failed")
        return jsonify({"error": str(e)}), 502

    return jsonify({
        "embeddings": embeddings,
        "model": model or "default",
        "count": len(embeddings),
    })


# ---------------------------------------------------------------------------
# Generic vector DB endpoints
# ---------------------------------------------------------------------------

# Allowlist of tables that can be queried via the vector API.
# Prevents SQL injection — only these table names are accepted.
_ALLOWED_TABLES: set[str] | None = None


def _get_allowed_tables() -> set[str]:
    global _ALLOWED_TABLES
    if _ALLOWED_TABLES is None:
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                # Find all tables that have a column of type 'vector'
                cur.execute("""
                    SELECT DISTINCT c.relname
                    FROM pg_class c
                    JOIN pg_attribute a ON a.attrelid = c.oid
                    JOIN pg_type t ON t.oid = a.atttypid
                    WHERE t.typname = 'vector'
                      AND c.relkind = 'r'
                      AND a.attnum > 0
                """)
                _ALLOWED_TABLES = {row[0] for row in cur.fetchall()}
        finally:
            conn.close()
    return _ALLOWED_TABLES


def _validate_table(table: str) -> str | None:
    """Return an error message if the table is not allowed, else None."""
    allowed = _get_allowed_tables()
    if table not in allowed:
        return f"Table '{table}' not found. Available: {sorted(allowed)}"
    return None


@app.route("/vector", methods=["GET"])
def vector_list_tables():
    """List all tables with vector embedding columns."""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT c.relname,
                       pg_size_pretty(pg_total_relation_size(c.oid)) AS size,
                       (SELECT count(*) FROM pg_class WHERE oid = c.oid) AS dummy
                FROM pg_class c
                JOIN pg_attribute a ON a.attrelid = c.oid
                JOIN pg_type t ON t.oid = a.atttypid
                WHERE t.typname = 'vector'
                  AND c.relkind = 'r'
                  AND a.attnum > 0
                ORDER BY c.relname
            """)
            tables = []
            for row in cur.fetchall():
                name = row[0]
                size = row[1]
                cur.execute(f"SELECT count(*) FROM {name}")  # noqa: S608 — name validated by pg_class query
                count = cur.fetchone()[0]
                cur.execute(f"SELECT vector_dims(embedding) FROM {name} LIMIT 1")
                dim_row = cur.fetchone()
                dim = dim_row[0] if dim_row else None
                tables.append({
                    "table": name,
                    "rows": count,
                    "size": size,
                    "embedding_dim": dim,
                })
    finally:
        conn.close()

    return jsonify({"tables": tables})


@app.route("/vector/<table>/schema", methods=["GET"])
def vector_schema(table):
    """Get column names and types for a table."""
    err = _validate_table(table)
    if err:
        return jsonify({"error": err}), 404

    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT column_name, data_type
                   FROM information_schema.columns
                   WHERE table_name = %s
                   ORDER BY ordinal_position""",
                (table,),
            )
            columns = [{"name": r[0], "type": r[1]} for r in cur.fetchall()]
    finally:
        conn.close()

    return jsonify({"table": table, "columns": columns})


@app.route("/vector/<table>/query", methods=["POST"])
def vector_query(table):
    """Semantic vector query on any table.

    Request body:
        {
            "query": "natural language text to embed and search",
            "embedding": [0.1, ...],      // OR provide a pre-computed vector
            "columns": ["col1", "col2"],   // columns to return (default: all non-embedding)
            "filter": {"col": "value"},    // exact-match WHERE filters
            "limit": 10
        }

    Provide either "query" (will be embedded) or "embedding" (pre-computed vector).
    """
    err = _validate_table(table)
    if err:
        return jsonify({"error": err}), 404

    data = request.get_json(force=True)
    query_text = data.get("query")
    embedding = data.get("embedding")
    limit = data.get("limit", 10)
    filters = data.get("filter", {})
    columns = data.get("columns")

    if not query_text and not embedding:
        return jsonify({"error": "provide either 'query' or 'embedding'"}), 400

    # Get the vector
    if embedding:
        vector = [float(x) for x in embedding]
    else:
        vector = [float(x) for x in embed_texts([query_text])[0]]

    # Build column list
    if not columns:
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT column_name FROM information_schema.columns
                       WHERE table_name = %s AND data_type != 'USER-DEFINED'
                       ORDER BY ordinal_position""",
                    (table,),
                )
                columns = [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    # Build WHERE clause from filters
    where_parts = []
    filter_params: list = []
    for col, val in filters.items():
        if not col.replace("_", "").isalnum():
            return jsonify({"error": f"invalid column name: {col}"}), 400
        where_parts.append(f"{col} = %s")
        filter_params.append(val)

    where_clause = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

    # Validate requested columns
    for col in columns:
        if not col.replace("_", "").isalnum():
            return jsonify({"error": f"invalid column name: {col}"}), 400

    select_cols = ", ".join(columns)
    # Param order matches SQL: SELECT <=> %s ... WHERE col = %s ... ORDER BY <=> %s LIMIT %s
    params: list = [vector] + filter_params + [vector, limit]

    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {select_cols}, embedding <=> %s::vector AS distance "
                f"FROM {table} {where_clause} "
                f"ORDER BY embedding <=> %s::vector ASC LIMIT %s",
                params,
            )
            col_names = columns + ["distance"]
            rows = [dict(zip(col_names, row)) for row in cur.fetchall()]
            # Convert non-serializable types
            for row in rows:
                for k, v in row.items():
                    if hasattr(v, "isoformat"):
                        row[k] = v.isoformat()
                    elif isinstance(v, float):
                        row[k] = round(v, 6)
    finally:
        conn.close()

    return jsonify({"table": table, "count": len(rows), "results": rows})


@app.route("/vector/<table>/upsert", methods=["POST"])
def vector_upsert(table):
    """Insert or update rows with embeddings.

    Request body:
        {
            "rows": [
                {"content": "...", "path": "...", ...},
                ...
            ],
            "embed_column": "content",        // which column to generate embeddings from
            "conflict_columns": ["repo", "path", "chunk_index", "content_hash"]  // for ON CONFLICT
        }

    Each row must include all required columns. The embedding will be generated
    from the embed_column value if no "embedding" key is present in the row.
    """
    err = _validate_table(table)
    if err:
        return jsonify({"error": err}), 404

    data = request.get_json(force=True)
    rows = data.get("rows", [])
    embed_column = data.get("embed_column", "content")
    conflict_columns = data.get("conflict_columns")

    if not rows:
        return jsonify({"error": "no rows provided"}), 400

    # Generate embeddings for rows that don't have one
    texts_to_embed = []
    embed_indices = []
    for i, row in enumerate(rows):
        if "embedding" not in row:
            text = row.get(embed_column, "")
            if not text:
                return jsonify({"error": f"row {i} missing '{embed_column}' for embedding"}), 400
            texts_to_embed.append(text)
            embed_indices.append(i)

    if texts_to_embed:
        embeddings = embed_texts(texts_to_embed)
        for idx, emb in zip(embed_indices, embeddings):
            rows[idx]["embedding"] = emb

    # Get column info for the table
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            # Get valid columns
            cur.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = %s",
                (table,),
            )
            valid_cols = {r[0] for r in cur.fetchall()}

            inserted = 0
            for row in rows:
                # Filter to valid columns only
                cols = {k: v for k, v in row.items() if k in valid_cols}
                if "embedding" not in cols:
                    continue

                col_names = list(cols.keys())
                # Validate column names
                for c in col_names:
                    if not c.replace("_", "").isalnum():
                        return jsonify({"error": f"invalid column name: {c}"}), 400

                placeholders = ", ".join([f"%({c})s" for c in col_names])
                col_list = ", ".join(col_names)

                if conflict_columns:
                    for c in conflict_columns:
                        if not c.replace("_", "").isalnum():
                            return jsonify({"error": f"invalid conflict column: {c}"}), 400
                    conflict = ", ".join(conflict_columns)
                    update_cols = [c for c in col_names if c not in conflict_columns and c != "id"]
                    update_set = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)
                    sql = (
                        f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) "
                        f"ON CONFLICT ({conflict}) DO UPDATE SET {update_set}"
                    )
                else:
                    sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"

                cur.execute(sql, cols)
                inserted += 1

        conn.commit()
    finally:
        conn.close()

    return jsonify({"table": table, "upserted": inserted})


@app.route("/vector/<table>/delete", methods=["DELETE"])
def vector_delete(table):
    """Delete rows matching filters.

    Request body:
        {"filter": {"repo": "my-project", "path": "old/file.py"}}
    """
    err = _validate_table(table)
    if err:
        return jsonify({"error": err}), 404

    data = request.get_json(force=True)
    filters = data.get("filter", {})
    if not filters:
        return jsonify({"error": "filter required — refusing to delete all rows"}), 400

    where_parts = []
    params = []
    for col, val in filters.items():
        if not col.replace("_", "").isalnum():
            return jsonify({"error": f"invalid column name: {col}"}), 400
        where_parts.append(f"{col} = %s")
        params.append(val)

    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"DELETE FROM {table} WHERE {' AND '.join(where_parts)}",
                params,
            )
            deleted = cur.rowcount
        conn.commit()
    finally:
        conn.close()

    return jsonify({"table": table, "deleted": deleted})


# ---------------------------------------------------------------------------
# Session search endpoints (higher-level, built on session_chunks)
# ---------------------------------------------------------------------------

def _result_to_dict(r):
    return {
        "project": r.project,
        "session_id": r.session_id,
        "agent_id": r.agent_id,
        "chunk_index": r.chunk_index,
        "content": r.content,
        "preview": r.preview,
        "message_type": r.message_type,
        "model": r.model,
        "git_branch": r.git_branch,
        "timestamp_start": r.timestamp_start,
        "timestamp_end": r.timestamp_end,
        "score": round(r.score, 4),
    }


@app.route("/search", methods=["POST"])
def search():
    """Search session histories.

    Request body:
        {"query": "...", "mode": "semantic|exact|fuzzy", "limit": 10,
         "project": null, "date_from": null, "date_to": null,
         "include_subagents": true, "threshold": 0.3}
    """
    data = request.get_json(force=True)
    query = data.get("query")
    if not query:
        return jsonify({"error": "missing 'query' field"}), 400

    mode = data.get("mode", "semantic")
    limit = data.get("limit", 10)

    filters = {}
    for key in ("project", "session_id", "date_from", "date_to", "git_branch", "model"):
        if data.get(key):
            filters[key] = data[key]
    if "include_subagents" in data:
        filters["include_subagents"] = data["include_subagents"]

    conn = get_conn()
    ensure_schema(conn)
    try:
        if mode == "semantic":
            results = semantic_search(conn, query, limit=limit, **filters)
        elif mode == "exact":
            results = exact_search(conn, query, limit=limit, **filters)
        elif mode == "fuzzy":
            threshold = data.get("threshold", 0.3)
            results = fuzzy_search(conn, query, limit=limit, threshold=threshold, **filters)
        else:
            return jsonify({"error": f"unknown mode: {mode}"}), 400
    finally:
        conn.close()

    return jsonify({
        "query": query,
        "mode": mode,
        "count": len(results),
        "results": [_result_to_dict(r) for r in results],
    })


@app.route("/context", methods=["POST"])
def context():
    """Get surrounding context for a search result.

    Request body:
        {"project": "...", "session_id": "...", "chunk_index": N, "window": 2, "agent_id": null}
    """
    data = request.get_json(force=True)
    project = data.get("project")
    session_id = data.get("session_id")
    chunk_index = data.get("chunk_index")

    if not all([project, session_id, chunk_index is not None]):
        return jsonify({"error": "missing project, session_id, or chunk_index"}), 400

    conn = get_conn()
    try:
        results = get_context(
            conn,
            project,
            session_id,
            chunk_index,
            window=data.get("window", 2),
            agent_id=data.get("agent_id"),
        )
    finally:
        conn.close()

    return jsonify({
        "chunks": [_result_to_dict(r) for r in results],
    })


@app.route("/sessions", methods=["GET"])
def sessions():
    """List indexed sessions with stats."""
    conn = get_conn()
    try:
        stats = get_stats(conn)
    finally:
        conn.close()

    return jsonify({"projects": stats})


@app.route("/stats", methods=["GET"])
def stats():
    """Get indexing statistics."""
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

    return jsonify({
        "total_chunks": total,
        "projects": projects,
        "sessions": session_count,
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "remember"})


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Remember API server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=7843)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO)
    log.info(f"Starting remember API on {args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
