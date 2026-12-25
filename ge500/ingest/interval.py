"""Ingest /1h and /24h interval averages. Idempotent: (item_id, interval_start)
is the primary key and re-ingestion inserts nothing new."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

import psycopg

from ge500.api.client import IntervalPrices, WikiClient
from ge500.ingest.common import RowParseError, ensure_items_exist, parse_item_id, price, volume
from ge500.ingest.raw import store_raw
from ge500.ingest.runs import IngestRun
from ge500.ingest.timestamps import utc_now

log = logging.getLogger(__name__)

TABLES = {
    "/5m": ("price_observations_5m", "ingest_5m"),
    "/1h": ("price_observations_hourly", "ingest_hourly"),
    "/24h": ("price_observations_daily", "ingest_daily"),
}
LENGTH = {"/5m": timedelta(minutes=5), "/1h": timedelta(hours=1), "/24h": timedelta(days=1)}
# An answer without a single item can be the source running late. After this long it's taken as final.
EMPTY_IS_FINAL_AFTER = timedelta(hours=6)


def _parse_rows(resp: IntervalPrices) -> tuple[list[tuple], list[str]]:
    rows, bad = [], []
    for key, obj in resp.data.items():
        try:
            if not isinstance(obj, dict):
                raise RowParseError(f"entry for {key!r} is not an object")
            rows.append((
                parse_item_id(key),
                resp.interval_start,
                price(obj, "avgHighPrice"),
                price(obj, "avgLowPrice"),
                volume(obj, "highPriceVolume"),
                volume(obj, "lowPriceVolume"),
            ))
        except RowParseError as exc:
            bad.append(str(exc))
    return rows, bad


def ingest_interval(
    conn: psycopg.Connection,
    client: WikiClient,
    endpoint: str,
    interval_start: datetime,
    provenance: str = "observed",
) -> IngestRun:
    table, job_name = TABLES[endpoint]
    if interval_start + LENGTH[endpoint] > utc_now():
        raise ValueError(f"{endpoint} {interval_start} isn't over yet; its averages would be stored half done")
    with IngestRun(conn, job_name, endpoint=endpoint, target_interval=interval_start) as run:
        # Resolve the method by name rather than building a dict of all three:
        # a dict literal evaluates every attribute, so an hourly ingest would
        # fail on a client that does not implement the five-minute endpoint.
        fetch = getattr(client, {"/5m": "five_min", "/1h": "hour", "/24h": "day"}[endpoint])
        resp = fetch(interval_start)
        run.rows_received = len(resp.data)
        # Another interval than the one asked for is kept under its own label. The run then says which one it
        # fetched, so that the one asked for still counts as missing.
        run.target_interval = resp.interval_start
        if resp.interval_start + LENGTH[endpoint] > utc_now():
            raise ValueError(f"{endpoint} answered with {resp.interval_start}, which isn't over yet")
        if not resp.data and utc_now() - interval_start > LENGTH[endpoint] + EMPTY_IS_FINAL_AFTER:
            log.warning("%s: the source has nothing for %s; not asking again", endpoint, interval_start)
            return run

        rows, bad = _parse_rows(resp)
        if bad:
            log.warning("%s %s: skipped %d malformed entries; first: %s",
                        endpoint, resp.interval_start, len(bad), bad[0])
        if not rows:
            raise ValueError(f"{endpoint} returned zero parseable rows for {interval_start}")

        ensure_items_exist(conn, {r[0] for r in rows})

        with conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM {table} WHERE interval_start = %s",
                        (resp.interval_start,))
            before = cur.fetchone()[0]
            cur.executemany(
                f"""INSERT INTO {table}
                    (item_id, interval_start, avg_high_price, avg_low_price,
                     high_price_volume, low_price_volume, provenance)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (item_id, interval_start) DO NOTHING""",
                [r + (provenance,) for r in rows],
            )
            cur.execute(f"SELECT count(*) FROM {table} WHERE interval_start = %s",
                        (resp.interval_start,))
            after = cur.fetchone()[0]

        run.rows_inserted = after - before
        run.rows_skipped = len(rows) - run.rows_inserted + len(bad)
        store_raw(conn, endpoint, {"timestamp": int(resp.interval_start.timestamp())}, resp.raw)
    return run
