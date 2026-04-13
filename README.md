# remember

Search past Claude Code session histories using semantic, exact, and fuzzy search.
Indexes session JSONL files into PostgreSQL with pgvector embeddings for fast retrieval.

## Prerequisites

- **Python 3.11+**
- **PostgreSQL** with extensions: `vector` (pgvector), `pg_trgm` (trigram)
- **Ollama** with an embedding model (default: `qwen3-embedding:0.6b`)

## Installation

```sh
pip install -e .
```

This installs three CLI commands: `remember`, `remember-mcp`, `remember-index`.

## Configuration

All settings via environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `REMEMBER_PGHOST` | `localhost` | PostgreSQL host |
| `REMEMBER_PGPORT` | `5433` | PostgreSQL port |
| `REMEMBER_PGDB` | `semantic_search` | Database name |
| `REMEMBER_PGUSER` | (system user) | Database user |
| `REMEMBER_OLLAMA_URL` | `http://localhost:11434` | Ollama API endpoint |
| `REMEMBER_EMBEDDING_MODEL` | `qwen3-embedding:0.6b` | Embedding model |
| `REMEMBER_API_URL` | (none) | Remote HTTP API URL |
| `REMEMBER_USE_API` | (auto) | Force local or remote mode |
| `REMEMBER_SESSIONS_ROOT` | `~/.claude/projects` | Where session files live |

## Deployment Modes

### Local Mode

Everything runs on one machine. Set up PostgreSQL, install Ollama, pull the embedding model,
and point the indexer at your Claude Code session files:

```sh
# Pull the embedding model
ollama pull qwen3-embedding:0.6b

# Create the database
createdb semantic_search
psql semantic_search -c "CREATE EXTENSION vector; CREATE EXTENSION pg_trgm;"

# Index your sessions
remember-index

# Search
remember search "how did I set up authentication"
```

### Remote Mode

Run the API server + PostgreSQL + Ollama on a server. Connect from your laptop via HTTP:

```sh
# On the server:
python -m remember.api_server --host 0.0.0.0 --port 7843

# On your laptop:
export REMEMBER_API_URL=https://your-server:7843
remember search "how did I set up authentication"
```

For the MCP proxy, set the API URL in `remember-mcp-local.py` or via environment variable.

### Session Syncing

If running in remote mode, sync session files to the server. Example with rsync:

```sh
rsync -az ~/.claude/projects/ your-server:~/sessions/projects/
```

Then set `REMEMBER_SESSIONS_ROOT` on the server to point at the synced location.

## CLI Usage

### Search

```sh
remember search "your query"                    # semantic search (default)
remember search --mode exact "error message"    # exact substring match
remember search --mode fuzzy "approx text"      # fuzzy trigram match
remember search --project crucible-cli "query"  # filter by project
remember search --date-from 2026-01-01 "query"  # filter by date
remember search --limit 20 "query"              # more results
remember search --no-subagents "query"          # exclude subagent sessions
remember search --full "query"                  # show full content (not truncated)
remember search --json-output "query"           # JSON output
remember search --local "query"                 # force direct DB (skip API)
```

### Context

Get surrounding conversation chunks for a search result:

```sh
remember context PROJECT SESSION_ID CHUNK_INDEX
remember context --window 5 PROJECT SESSION_ID CHUNK_INDEX
```

### Sessions

```sh
remember sessions          # list indexed sessions with stats
remember sessions --local  # force direct DB
```

### Indexing

```sh
remember-index             # incremental index (only new/changed files)
remember-index --force     # full re-index
remember-index --quiet     # suppress progress output
```

### Stats

```sh
remember stats             # total chunks, projects, sessions
```

## MCP Server

Three tools for AI agent integration:

### session_search

Search session histories.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `query` | string | (required) | Search query |
| `mode` | string | `"semantic"` | `semantic`, `exact`, or `fuzzy` |
| `project` | string | (none) | Filter by project name |
| `limit` | integer | `10` | Max results |
| `date_from` | string | (none) | Earliest date (ISO 8601) |
| `date_to` | string | (none) | Latest date (ISO 8601) |
| `include_subagents` | boolean | `true` | Include subagent sessions |

### session_list

List indexed sessions with chunk counts and date ranges. No parameters.

### session_context

Get surrounding chunks for a search result.

| Parameter | Type | Default | Description |
|---|---|---|---|
| `project` | string | (required) | Project name |
| `session_id` | string | (required) | Session ID |
| `chunk_index` | integer | (required) | Chunk index |
| `window` | integer | `2` | Number of surrounding chunks |

### MCP Setup

**Direct mode** (server has DB access):

```json
{
  "remember": {
    "command": "remember-mcp",
    "env": {}
  }
}
```

**Proxy mode** (laptop connects to remote API):

```json
{
  "remember": {
    "command": "uv",
    "args": ["run", "--script", "/path/to/remember-mcp-local.py"],
    "env": {"REMEMBER_API_URL": "https://your-server:7843"}
  }
}
```

## HTTP API

The API server exposes these endpoints:

| Method | Path | Description |
|---|---|---|
| POST | `/search` | Search sessions (query, mode, filters) |
| POST | `/context` | Get surrounding chunks |
| POST | `/embed` | Proxy to Ollama (single text or array) |
| GET | `/sessions` | List indexed sessions with stats |
| GET | `/stats` | Total chunks, projects, sessions |
| GET | `/health` | Health check |

Run: `python -m remember.api_server --host 0.0.0.0 --port 7843`

## Search Modes

- **Semantic**: embeds query with Ollama, finds nearest vectors via pgvector cosine distance. Best for natural language questions.
- **Exact**: case-insensitive substring match (`ILIKE`). Best for error messages, function names, specific text.
- **Fuzzy**: PostgreSQL `word_similarity()` with trigram index. Best for approximate matches when you don't remember exact wording.

## How Indexing Works

1. Discovers `.jsonl` session files under the sessions root
2. Parses Claude Code JSONL format — extracts user/assistant messages with metadata
3. Groups messages into user+assistant exchanges
4. Chunks exchanges (target 1500 chars, max 2000, 200 char overlap)
5. Generates 1024-dim embeddings via Ollama
6. Upserts into PostgreSQL with conflict resolution
7. Saves manifest for incremental re-indexing

The indexer only processes new/changed files on subsequent runs (tracked via file mtime/size in manifests).

## License

MIT OR Apache-2.0
