"""Backfill item history from /timeseries (one request per item — throttled).

Provenance: rows land as 'source_historical', never 'observed'. Live rows are
never overwritten (ON CONFLICT DO NOTHING), so a backfill can never clobber
what the collector actually observed.

Resume-safe: commits after every item and skips items that already have
substantial coverage, so an interrupted run just continues where it left off.

API v2 asks for a `lookback` rather than a timestep and does not guarantee the
timestep it answers with, so every response's step is checked against the table
it would land in. The newest point is the source's still-open interval; it is
dropped, or it would claim the (item, day) key before the collector's completed
/24h observation arrives and the observation would then be skipped forever.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta

import psycopg

from ge500.api.client import MalformedResponseError, WikiApiError, WikiClient
from ge500.ingest.common import RowParseError, price, volume
from ge500.ingest.runs import IngestRun
from ge500.ingest.timestamps import from_unix, utc_now

log = logging.getLogger(__name__)

TIMESTEP_TABLE = {
    "24h": "price_observations_daily",
    "1h": "price_observations_hourly",
}
# timestep we store -> (v2 lookback that yields it, step in seconds, window days,
# coverage at which an item is not worth re-fetching on resume)
LOOKBACKS = {
    "24h": ("1y", 86400, 366, 350),
    "1h": ("7d", 3600, 8, 160),
}


def _step_ok(series, step_seconds: int) -> tuple[bool, int | None]:
    """Does the response's timestep match the table? Uses the source-reported
    step; responses without one fall back to point spacing, where sparse items
    skip untraded intervals, so any whole multiple of the step is consistent and
    only a FINER spacing proves the wrong granularity."""
    if series.timestep:
        return series.timestep == step_seconds, series.timestep
    stamps = sorted(p["timestamp"] for p in series.points
                    if isinstance(p, dict) and isinstance(p.get("timestamp"), int))
    gaps = [b - a for a, b in zip(stamps, stamps[1:]) if b > a]
    if not gaps:
        return True, None
    return all(g % step_seconds == 0 for g in gaps), min(gaps)


def backfill_timeseries(
    conn: psycopg.Connection,
    client: WikiClient,
    timestep: str = "24h",
    item_ids: list[int] | None = None,
    limit: int | None = None,
    sleep_seconds: float = 1.0,
    include_covered: bool = False,
    sleep=time.sleep,
) -> IngestRun:
    if timestep not in TIMESTEP_TABLE:
        raise ValueError(f"unsupported timestep {timestep!r}; use one of {sorted(TIMESTEP_TABLE)}")
    table = TIMESTEP_TABLE[timestep]
    lookback, step_seconds, window_days, skip_threshold = LOOKBACKS[timestep]
    window_start = utc_now() - timedelta(days=window_days)

    with conn.cursor() as cur:
        if item_ids:
            targets = sorted(set(item_ids))
        else:
            # Highest observed traded value first: if a run is interrupted, the
            # items that matter for index work are already covered.
            cur.execute(
                """SELECT i.item_id
                   FROM items i
                   LEFT JOIN (
                       SELECT item_id,
                              sum(coalesce(avg_high_price * high_price_volume, 0)
                                  + coalesce(avg_low_price * low_price_volume, 0)) AS tv
                       FROM price_observations_daily
                       WHERE provenance = 'observed'
                       GROUP BY item_id) t USING (item_id)
                   WHERE NOT i.is_stub AND i.removed_from_mapping_at IS NULL
                   ORDER BY t.tv DESC NULLS LAST, i.item_id"""
            )
            targets = [r[0] for r in cur.fetchall()]
        if not include_covered:
            cur.execute(
                f"""SELECT item_id, count(*) FROM {table}
                    WHERE interval_start >= %s GROUP BY item_id""",
                (window_start,),
            )
            coverage = dict(cur.fetchall())
            targets = [i for i in targets if coverage.get(i, 0) < skip_threshold]
    if limit:
        targets = targets[:limit]

    log.info("backfill %s: %d item(s) to fetch, %.1fs between requests", timestep, len(targets), sleep_seconds)

    with IngestRun(conn, f"backfill_timeseries_{timestep}", endpoint="/timeseries", commits_as_it_goes=True) as run:
        errors = 0
        for n, item_id in enumerate(targets):
            run.requests = n + 1
            if n:
                sleep(sleep_seconds)  # politeness: never hammer the community API
            try:
                series = client.timeseries(item_id, lookback=lookback)
                ok, step = _step_ok(series, step_seconds)
                if not ok:
                    raise MalformedResponseError(
                        f"/timeseries lookback={lookback} answered with a {step}s step, "
                        f"not {step_seconds}s; refusing to write it into {table}")
            except WikiApiError as exc:
                errors += 1
                run.failed_requests = errors
                log.warning("timeseries %s failed: %s", item_id, exc)
                if errors >= 10 and errors > n * 0.5:
                    raise WikiApiError(f"aborting backfill: {errors} errors in {n + 1} requests") from exc
                continue

            rows, bad, still_open = [], 0, 0
            now_unix = utc_now().timestamp()
            for point in series.points:
                try:
                    if not isinstance(point, dict) or not isinstance(point.get("timestamp"), int):
                        raise RowParseError(f"bad point for item {item_id}")
                    if point["timestamp"] + step_seconds > now_unix:
                        still_open += 1  # interval not finished at the source yet
                        continue
                    rows.append((
                        item_id,
                        from_unix(point["timestamp"]),
                        price(point, "avgHighPrice"),
                        price(point, "avgLowPrice"),
                        volume(point, "highPriceVolume"),
                        volume(point, "lowPriceVolume"),
                    ))
                except RowParseError:
                    bad += 1
            run.rows_received += len(series.points)

            with conn.cursor() as cur:
                cur.execute(f"SELECT count(*) FROM {table} WHERE item_id = %s", (item_id,))
                before = cur.fetchone()[0]
                cur.executemany(
                    f"""INSERT INTO {table}
                        (item_id, interval_start, avg_high_price, avg_low_price,
                         high_price_volume, low_price_volume, provenance)
                        VALUES (%s, %s, %s, %s, %s, %s, 'source_historical')
                        ON CONFLICT (item_id, interval_start) DO NOTHING""",
                    rows,
                )
                cur.execute(f"SELECT count(*) FROM {table} WHERE item_id = %s", (item_id,))
                inserted = cur.fetchone()[0] - before
            run.rows_inserted += inserted
            run.rows_skipped += len(rows) - inserted + bad + still_open
            conn.commit()  # per-item commit: interruption loses at most one item
            if (n + 1) % 100 == 0:
                log.info("backfill progress: %d/%d items, %d rows inserted",
                         n + 1, len(targets), run.rows_inserted)
        if errors and errors == run.requests:
            raise WikiApiError(f"all {errors} requests failed")
    return run
