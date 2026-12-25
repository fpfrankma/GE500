"""Backfill 5-minute observations.

The wiki serves /5m for explicit past timestamps roughly a week back, which is
exactly the window a trading backtest needs. Rows land as 'observed' because the
source recorded them contemporaneously at the same resolution the collector
gathers now — the only difference is when we asked for them.

Resume-safe: only missing intervals are fetched, newest first, so an interrupted
run loses nothing and a re-run is cheap.
"""

from __future__ import annotations

import logging
import time

import psycopg

from ge500.api.client import WikiApiError, WikiClient
from ge500.ingest.interval import ingest_interval
from ge500.ingest.runs import IngestRun
from ge500.ingest.timestamps import FIVE_MIN, five_min_range, prev_completed_5m, utc_now

log = logging.getLogger(__name__)


def backfill_fivemin(conn: psycopg.Connection, client: WikiClient, hours: int = 168,
                     sleep_seconds: float = 0.6) -> IngestRun:
    target = prev_completed_5m(utc_now())
    expected = five_min_range(target - FIVE_MIN * (hours * 12), target)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT interval_start FROM price_observations_5m "
            "WHERE interval_start = ANY(%s)", (expected,))
        present = {r[0] for r in cur.fetchall()}
    missing = [t for t in expected if t not in present]
    log.info("5m backfill: %d of %d intervals missing over %dh", len(missing), len(expected), hours)

    with IngestRun(conn, "backfill_fivemin", endpoint="/5m") as run:
        errors = 0
        for n, interval in enumerate(reversed(missing)):
            run.requests = n + 1
            if n:
                time.sleep(sleep_seconds)
            try:
                sub = ingest_interval(conn, client, "/5m", interval)
                run.rows_received += sub.rows_received
                run.rows_inserted += sub.rows_inserted
                run.rows_skipped += sub.rows_skipped
                conn.commit()
            except (WikiApiError, ValueError) as exc:
                errors += 1
                run.failed_requests = errors
                log.warning("5m %s failed: %s", interval, exc)
                if errors >= 15 and errors > n * 0.5:
                    raise
            if (n + 1) % 100 == 0:
                log.info("5m backfill: %d/%d intervals, %d rows", n + 1, len(missing),
                         run.rows_inserted)
        if errors and errors == run.requests:
            raise WikiApiError(f"all {errors} requests failed")
    return run
