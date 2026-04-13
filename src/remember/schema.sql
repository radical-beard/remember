CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS session_chunks (
    id              BIGSERIAL PRIMARY KEY,
    project         TEXT NOT NULL,
    session_id      TEXT NOT NULL,
    agent_id        TEXT,
    chunk_index     INTEGER NOT NULL,
    content_hash    TEXT NOT NULL,
    content         TEXT NOT NULL,
    preview         TEXT,
    message_type    TEXT,
    git_branch      TEXT,
    model           TEXT,
    timestamp_start TIMESTAMPTZ,
    timestamp_end   TIMESTAMPTZ,
    meta            JSONB DEFAULT '{}',
    embedding       vector(1024),
    source_file     TEXT NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project, session_id, agent_id, chunk_index, content_hash)
);

CREATE INDEX IF NOT EXISTS session_chunks_project_idx
    ON session_chunks (project);
CREATE INDEX IF NOT EXISTS session_chunks_session_idx
    ON session_chunks (session_id);
CREATE INDEX IF NOT EXISTS session_chunks_timestamp_idx
    ON session_chunks (timestamp_start DESC);
CREATE INDEX IF NOT EXISTS session_chunks_content_trgm_idx
    ON session_chunks USING gin (content gin_trgm_ops);
