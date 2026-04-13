# AGENTS.md

## Before You Start

Read `CLAUDE.md` for architecture and configuration, `README.md` for usage, and the source module for whatever you're changing.

## Commands

```sh
pip install -e .                        # install
remember search "your query"            # semantic search
remember search --mode exact "text"     # exact substring search
remember search --mode fuzzy "approx"   # fuzzy search
remember sessions                       # list indexed sessions
remember stats                          # show stats
remember-index                          # run indexer
remember-index --force                  # full re-index
```

## Testing

No automated test suite currently. Test changes manually:
1. Run `remember search "test query"` and verify results
2. Run `remember sessions` and verify output
3. For indexer changes: run `remember-index` on a small session set

## Project Structure

- `src/remember/` — all Python modules
- `remember-mcp-local.py` — standalone MCP proxy (separate from package)
- `scripts/` — sync and install scripts
- `launchd/` — macOS service definitions

## Code Style

- Python 3.11+, type hints where practical
- Click for CLI, Flask for API
- psycopg v3 (not psycopg2)
- Environment variables for all deployment-specific values
- Constants in `config.py`

## Boundaries

### Always Do
- Use environment variables for hosts, ports, paths
- Support both local and remote modes
- Handle missing DB / API gracefully in CLI

### Ask First
- Changing the chunking algorithm (affects all indexed data)
- Changing the schema (requires migration)
- Adding new search modes
- Adding dependencies

### Never Do
- Hardcode hostnames, usernames, or paths
- Store data outside PostgreSQL (except manifests)
- Break the incremental indexing manifest system
