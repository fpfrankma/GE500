"""Ingest /latest: point-in-time snapshots of the most recent instant-buy (high)
and instant-sell (low) transactions per item.

An item's snapshot is stored ONLY when its (high, high_time, low, low_time)
tuple differs from the most recent one we hold — repeated fetches of an
unchanged market add zero rows. This keeps the table informative for
spread/liquidity research without accumulating redundant copies.
"""

from __future__ import annotations

import logging

import psycopg

from ge500.api.client import WikiClient
from ge500.ingest.common import RowParseError, ensure_items_exist, opt_number, parse_item_id
from ge500.ingest.runs import IngestRun
from ge500.ingest.timestamps import from_unix, utc_now

log = logging.getLogger(__name__)


def ingest_latest(conn: psycopg.Connection, client: WikiClient) -> IngestRun:
    with IngestRun(conn, "ingest_latest", endpoint="/latest") as run:
        data, _raw = client.latest()
        run.rows_received = len(data)
        fetched_at = utc_now()

        parsed, bad = {}, []
        for key, obj in data.items():
            try:
                if not isinstance(obj, dict):
                    raise RowParseError(f"entry for {key!r} is not an object")
                item_id = parse_item_id(key)
                high, low = opt_number(obj, "high"), opt_number(obj, "low")
                high_time = obj.get("highTime")
                low_time = obj.get("lowTime")
                parsed[item_id] = (
                    None if high is None else int(high),
                    None if high_time is None else from_unix(high_time),
                    None if low is None else int(low),
                    None if low_time is None else from_unix(low_time),
                )
            except (RowParseError, OSError, OverflowError, ValueError) as exc:
                bad.append(f"{key}: {exc}")
        if bad:
            log.warning("latest: skipped %d malformed entries; first: %s", len(bad), bad[0])
        if not parsed:
            raise ValueError("/latest returned zero parseable rows")

        ensure_items_exist(conn, set(parsed))

        with conn.cursor() as cur:
            cur.execute(
                """SELECT DISTINCT ON (item_id)
                       item_id, high_price, high_time, low_price, low_time
                   FROM latest_price_snapshots
                   ORDER BY item_id, fetched_at DESC"""
            )
            previous = {row[0]: tuple(row[1:]) for row in cur.fetchall()}

            to_insert = [
                (item_id, fetched_at, *vals)
                for item_id, vals in parsed.items()
                if previous.get(item_id) != vals
            ]
            if to_insert:
                cur.executemany(
                    """INSERT INTO latest_price_snapshots
                       (item_id, fetched_at, high_price, high_time, low_price, low_time)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (item_id, fetched_at) DO NOTHING""",
                    to_insert,
                )

        run.rows_inserted = len(to_insert)
        run.rows_skipped = len(parsed) - len(to_insert) + len(bad)
    return run
