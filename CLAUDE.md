# remember

Indexes and searches past Claude Code session histories using semantic, exact, and fuzzy search. PostgreSQL/pgvector backend with Ollama embeddings.

## Architecture

Two deployment modes:

1. **Local mode**: PostgreSQL + Ollama + indexer all run on the same machine
2. **Remote mode**: API server + PostgreSQL + Ollama on a server, CLI/MCP on laptop connecting via HTTP

```
Session JSONL files (~/.claude/projects/)
  -> sync to server (rsync/syncthing)
  -> indexer: parse -> chunk -> embed (Ollama) -> store (PostgreSQL + pgvector)
  -> search: CLI / HTTP API / MCP server
```

## Module Reference

| Module | Purpose |
|---|---|
| `cli.py` | Click CLI — search, context, sessions, index, stats |
| `api_server.py` | Flask HTTP API (runs on server) — /search, /context, /sessions, /embed |
| `api_client.py` | HTTP client for remote API |
| `mcp_server.py` | MCP server (runs on server, direct DB access) |
| `indexer.py` | Session indexing pipeline — parse, chunk, embed, store |
| `parser.py` | JSONL parser — extracts messages from Claude Code session files |
| `chunker.py` | Groups messages into exchanges, splits into embeddable chunks |
| `embedder.py` | Ollama embedding client (direct or via HTTP API) |
| `search.py` | Search functions — semantic (pgvector), exact (ILIKE), fuzzy (trigram) |
| `store.py` | Database write operations — upsert_chunks, delete_session |
| `db.py` | PostgreSQL connection + schema setup |
| `config.py` | Configuration — env vars, defaults, chunking params |
| `manifest.py` | Tracks indexed files for incremental updates |
| `schema.sql` | Table definitions + indexes |

`remember-mcp-local.py` is a standalone MCP proxy that forwards to the remote HTTP API.

## Indexing Pipeline

1. **Discover** sessions: scan `~/.claude/projects/` (or synced mirror) for `.jsonl` files
2. **Parse** JSONL: extract user + assistant messages, tool names, metadata (`parser.py`)
3. **Group** into exchanges: pair user messages with assistant responses (`chunker.py`)
4. **Chunk**: merge short exchanges, split long ones at paragraph boundaries (target 1500 chars, max 2000)
5. **Embed**: generate 1024-dim vectors via Ollama (`embedder.py`)
6. **Store**: upsert chunks with embeddings into `session_chunks` table (`store.py`)
7. **Manifest**: track file mtime/size for incremental re-indexing (`manifest.py`)

## Search Modes

- **Semantic**: embed query, find nearest vectors via pgvector `<=>` operator
- **Exact**: case-insensitive substring match via `ILIKE` + trigram index
- **Fuzzy**: approximate match via PostgreSQL `word_similarity()` with trigram index

All modes support filtering by: project, session_id, date range, git_branch, model, include_subagents.

## Database Schema

PostgreSQL with extensions: `vector` (pgvector), `pg_trgm` (trigram).

**`session_chunks` table**: id, project, session_id, agent_id, chunk_index, content_hash, content, preview, message_type, git_branch, model, timestamp_start, timestamp_end, meta (JSONB), embedding (vector(1024)), source_file, updated_at.

Unique constraint: `(project, session_id, agent_id, chunk_index, content_hash)`.

## MCP Tools

Three tools exposed via MCP:

1. **session_search**(query, mode="semantic", project=None, limit=10, date_from=None, date_to=None, include_subagents=true)
2. **session_list**() — indexed sessions with chunk counts per project
3. **session_context**(project, session_id, chunk_index, window=2) — surrounding chunks

## Configuration

All settings via environment variables (`config.py`):

| Variable | Default | Purpose |
|---|---|---|
| `REMEMBER_PGHOST` | `localhost` | PostgreSQL host |
| `REMEMBER_PGPORT` | `5433` | PostgreSQL port |
| `REMEMBER_PGDB` | `semantic_search` | Database name |
| `REMEMBER_PGUSER` | (system user) | Database user |
| `REMEMBER_OLLAMA_URL` | `http://localhost:11434` | Ollama API endpoint |
| `REMEMBER_EMBEDDING_MODEL` | `qwen3-embedding:0.6b` | Embedding model (1024-dim) |
| `REMEMBER_API_URL` | (none) | Remote API URL (enables remote mode) |
| `REMEMBER_USE_API` | (auto) | Force API mode on/off |
| `REMEMBER_SESSIONS_ROOT` | `~/.claude/projects` | Session files location (for indexer) |
| `REMEMBER_MANIFEST_ROOT` | `~/.config/opencode/.runtime/...` | Manifest storage |

## Building & Testing

```sh
pip install -e .           # install in development mode
remember search "query"    # CLI search
remember sessions          # list indexed sessions
remember stats             # show stats
remember-index             # run indexer
remember-index --force     # full re-index
```

**API server**: `python -m remember.api_server` (default port 7843)

**No automated test suite** — this is a known gap. Manual testing via CLI.

## Coding Standards

- Python 3.11+, type hints where practical
- Click for CLI, Flask for HTTP API
- `psycopg` (v3) for PostgreSQL, `requests` for HTTP
- All persistent data in PostgreSQL, manifests in config dir
- Chunking parameters are constants in `config.py` — don't change without re-indexing
- No hardcoded hostnames or paths — use environment variables for all deployment-specific values
