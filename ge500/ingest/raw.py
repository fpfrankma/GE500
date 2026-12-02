"""Raw payload archival (gzip in raw_payloads). See policy note in sql/001_init.sql."""

from __future__ import annotations

import gzip
import hashlib
import json

import psycopg


def store_raw(
    conn: psycopg.Connection,
    endpoint: str,
    params: dict | None,
    raw: bytes,
    only_if_changed: bool = False,
) -> bool:
    """Archive a raw response. Returns True if stored, False if skipped as duplicate."""
    sha = hashlib.sha256(raw).hexdigest()
    with conn.cursor() as cur:
        if only_if_changed:
            cur.execute(
                "SELECT sha256 FROM raw_payloads WHERE endpoint = %s ORDER BY fetched_at DESC LIMIT 1",
                (endpoint,),
            )
            row = cur.fetchone()
            if row and row[0] == sha:
                return False
        cur.execute(
            """INSERT INTO raw_payloads (endpoint, params, sha256, byte_size_raw, content_gzip)
               VALUES (%s, %s, %s, %s, %s)""",
            (endpoint, json.dumps(params) if params else None, sha, len(raw), gzip.compress(raw, 6)),
        )
    return True
