---
name: add-search-mode
description: Guide for adding a new search mode to the remember system. Use when implementing a new way to search session histories beyond semantic, exact, and fuzzy.
---

# Adding a Search Mode

A new search mode requires changes across the search module, CLI, API server, API client, and MCP tools.

## Step 1: Implement the search function in `search.py`

Follow the pattern of `semantic_search()`, `exact_search()`, or `fuzzy_search()`:

```python
def my_search(conn, query, limit=10, project=None, session_id=None,
              date_from=None, date_to=None, git_branch=None,
              model=None, include_subagents=True):
    # Build SQL query
    # Apply filters
    # Return list of result dicts with: project, session_id, agent_id,
    #   chunk_index, content, preview, score, timestamp_start, source_file, etc.
```

Key points:
- Accept the same filter parameters as existing modes for consistency
- Return the same result dict shape (search results are rendered generically)
- `score` field: lower is better for distance-based, higher for similarity-based

## Step 2: Add to CLI (`cli.py`)

Add the mode name to the `--mode` option's `type=click.Choice(["semantic", "exact", "fuzzy", "your_mode"])`.

The search command dispatches based on mode in the local-DB path. Add your mode to the if/elif chain.

## Step 3: Add to API server (`api_server.py`)

The `/search` endpoint reads `mode` from the request body. Add your mode to the dispatch logic.

## Step 4: Add to API client (`api_client.py`)

No changes needed — the client passes `mode` through to the server.

## Step 5: Add to MCP tools

Update the `mode` enum in both:
- `remember-mcp-local.py` — the `session_search` tool schema
- `src/remember/mcp_server.py` — the MCP server's tool definition

## Step 6: Update documentation

- `README.md` — add to the Search Modes section
- `CLAUDE.md` — add to the Search Modes list

## If the mode needs new database features

If your search mode requires a new index type or extension:
1. Add the schema change to `schema.sql`
2. Add a migration in `db.py`'s `ensure_schema()` function
3. If it needs data at index time (e.g., a new column), update `store.py` and `indexer.py`

## Checklist

- Search function in `search.py` with consistent interface
- CLI mode option updated in `cli.py`
- API server dispatch updated in `api_server.py`
- MCP tool schemas updated in both MCP files
- README.md and CLAUDE.md updated
- Manual test: `remember search --mode your_mode "test query"`
