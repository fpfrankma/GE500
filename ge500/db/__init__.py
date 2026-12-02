"""Database connection helpers (psycopg 3)."""

from __future__ import annotations

import psycopg


def connect(database_url: str) -> psycopg.Connection:
    """Open a connection with autocommit OFF: callers control transactions.

    The session timezone is pinned to UTC so timestamptz values come back with a
    UTC tzinfo — interval comparisons are TZ-safe either way, but logs and health
    output must display source intervals as the UTC they are.
    """
    return psycopg.connect(database_url, options="-c TimeZone=UTC")
