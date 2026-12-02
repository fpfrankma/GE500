"""Ingest /mapping: upsert item metadata, track first/last seen, clear stubs,
mark items that disappeared from the mapping."""

from __future__ import annotations

import logging

import psycopg

from ge500.api.client import WikiClient
from ge500.ingest.common import RowParseError
from ge500.ingest.raw import store_raw
from ge500.ingest.runs import IngestRun

log = logging.getLogger(__name__)

# A real mapping has ~4,600 entries; far fewer means a broken response and we
# must not mass-mark items as removed based on it.
MIN_VALID_ENTRIES = 3000


def _parse_entry(entry: dict) -> tuple | None:
    if not isinstance(entry, dict):
        raise RowParseError(f"mapping entry is not an object: {entry!r}")
    item_id, name = entry.get("id"), entry.get("name")
    if not isinstance(item_id, int) or not isinstance(name, str) or not name:
        raise RowParseError(f"mapping entry missing id/name: {entry!r}")
    def opt_int(key):
        v = entry.get(key)
        return v if isinstance(v, int) else None
    return (
        item_id,
        name,
        entry.get("examine") if isinstance(entry.get("examine"), str) else None,
        entry.get("members") if isinstance(entry.get("members"), bool) else None,
        opt_int("limit"),
        opt_int("value"),
        opt_int("highalch"),
        opt_int("lowalch"),
        entry.get("icon") if isinstance(entry.get("icon"), str) else None,
    )


def ingest_mapping(conn: psycopg.Connection, client: WikiClient) -> IngestRun:
    with IngestRun(conn, "ingest_mapping", endpoint="/mapping") as run:
        entries, raw = client.mapping()
        run.rows_received = len(entries)

        rows, bad = [], []
        for entry in entries:
            try:
                rows.append(_parse_entry(entry))
            except RowParseError as exc:
                bad.append(str(exc))
        if bad:
            # Malformed entries are skipped loudly, never silently.
            log.warning("mapping: skipped %d malformed entries; first: %s", len(bad), bad[0])
        if len(rows) < MIN_VALID_ENTRIES:
            raise ValueError(f"mapping suspiciously small ({len(rows)} valid entries); aborting")

        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO items (item_id, name, examine, members, buy_limit,
                                      ge_value, high_alch, low_alch, icon, is_stub)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, false)
                   ON CONFLICT (item_id) DO UPDATE SET
                       name = EXCLUDED.name,
                       examine = EXCLUDED.examine,
                       members = EXCLUDED.members,
                       buy_limit = EXCLUDED.buy_limit,
                       ge_value = EXCLUDED.ge_value,
                       high_alch = EXCLUDED.high_alch,
                       low_alch = EXCLUDED.low_alch,
                       icon = EXCLUDED.icon,
                       is_stub = false,
                       last_seen_at = now(),
                       removed_from_mapping_at = NULL""",
                rows,
            )
            seen_ids = [r[0] for r in rows]
            cur.execute(
                """UPDATE items SET removed_from_mapping_at = now()
                   WHERE removed_from_mapping_at IS NULL AND NOT is_stub
                     AND NOT (item_id = ANY(%s))""",
                (seen_ids,),
            )
            if cur.rowcount:
                log.warning("mapping: %d item(s) no longer present in mapping", cur.rowcount)

        run.rows_inserted = len(rows)
        run.rows_skipped = len(bad)
        store_raw(conn, "/mapping", None, raw, only_if_changed=True)
    return run
