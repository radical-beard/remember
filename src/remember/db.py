"""Database connection and schema management."""

from __future__ import annotations

from pathlib import Path

import psycopg

from .config import PGDATABASE, PGHOST, PGPORT, PGUSER

SCHEMA_SQL = (Path(__file__).parent / "schema.sql").read_text()


def get_conn() -> psycopg.Connection:
    kwargs: dict = {"host": PGHOST, "port": PGPORT, "dbname": PGDATABASE}
    if PGUSER:
        kwargs["user"] = PGUSER
    return psycopg.connect(**kwargs)


def ensure_schema(conn: psycopg.Connection) -> None:
    """Create the session_chunks table and indexes if they don't exist."""
    with conn.cursor() as cur:
        for statement in SCHEMA_SQL.split(";"):
            statement = statement.strip()
            if statement:
                cur.execute(statement)
    conn.commit()
