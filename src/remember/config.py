import os
from pathlib import Path

PGHOST = os.environ.get("REMEMBER_PGHOST", "localhost")
PGPORT = int(os.environ.get("REMEMBER_PGPORT", "5433"))
PGDATABASE = os.environ.get("REMEMBER_PGDB", "semantic_search")
PGUSER = os.environ.get("REMEMBER_PGUSER", os.environ.get("USER", ""))

OLLAMA_BASE_URL = os.environ.get("REMEMBER_OLLAMA_URL", "http://localhost:11434")
EMBEDDING_MODEL = os.environ.get("REMEMBER_EMBEDDING_MODEL", "qwen3-embedding:0.6b")
EMBEDDING_DIM = 1024

# Remote API server (the mac-mini HTTP endpoint)
# When set, embedder and search use this instead of direct Ollama/Postgres access
REMEMBER_API_URL = os.environ.get(
    "REMEMBER_API_URL", "https://jacobs-mac-mini.tail4052cc.ts.net"
)

# Where syncthing mirrors session data on the indexing machine
SESSIONS_ROOT = Path(
    os.environ.get(
        "REMEMBER_SESSIONS_ROOT",
        os.path.expanduser("~/Mirror/claude-sessions/projects"),
    )
)

# Where the original session data lives (on the laptop)
CLAUDE_PROJECTS = Path(os.path.expanduser("~/.claude/projects"))

MANIFEST_ROOT = Path(
    os.environ.get(
        "REMEMBER_MANIFEST_ROOT",
        os.path.expanduser("~/.config/opencode/.runtime/index-refresh/manifests"),
    )
)

# Chunking parameters
MAX_CHUNK_CHARS = 2000
TARGET_CHUNK_CHARS = 1500
CHUNK_OVERLAP_CHARS = 200
MIN_EXCHANGE_CHARS = 50
EMBEDDING_BATCH_SIZE = 32
