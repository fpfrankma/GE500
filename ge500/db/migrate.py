"""Plain-SQL migrations. Alembic adds nothing at one-schema scale; files in sql/
named NNN_description.sql are applied in order, each in its own transaction,
tracked in schema_migrations."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import psycopg

from ge500.config import PROJECT_ROOT

log = logging.getLogger(__name__)
SQL_DIR = PROJECT_ROOT / "sql"
MIGRATION_RE = re.compile(r"^(\d{3})_.+\.sql$")


def apply_migrations(conn: psycopg.Connection, sql_dir: Path = SQL_DIR) -> list[int]:
    """Apply pending migrations; returns versions applied."""
    with conn.cursor() as cur:
        cur.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                   version int PRIMARY KEY,
                   applied_at timestamptz NOT NULL DEFAULT now()
               )"""
        )
        conn.commit()
        cur.execute("SELECT version FROM schema_migrations")
        done = {row[0] for row in cur.fetchall()}

    applied = []
    for path in sorted(sql_dir.glob("*.sql")):
        m = MIGRATION_RE.match(path.name)
        if not m:
            continue
        version = int(m.group(1))
        if version in done:
            continue
        log.info("applying migration %s", path.name)
        with conn.cursor() as cur:
            cur.execute(path.read_text(encoding="utf-8"))
            cur.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
        conn.commit()
        applied.append(version)
    return applied
