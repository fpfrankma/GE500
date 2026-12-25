"""Precision refinement: give v1-ingested observations the decimals v2 serves.

API v1 rounds average prices to whole gp; v2 serves the same observation with
two decimals. On a 5 gp rune that rounding is up to 10% of the price, and from
2026-09-30 07:00Z the source has decimals to give. Rows the collector ingested
through v1 after that point are refined here.

This is the ONE change an observed row may receive, and only when the v2 row is
provably the same observation:

  * same item, same interval (the source's own interval label);
  * identical instant-buy and instant-sell volumes;
  * each side's price NULL in both, or |stored - v2| <= 0.5 (v1 = v2 rounded).

Anything else (a late-arriving trade changed the source's interval, a side
appeared or vanished) is left untouched and counted as a mismatch. Updated rows
get `refined_at`; the original v1 payloads stay in raw_payloads and the v2
payload that justified each update is archived beside them, so the refinement
is auditable and reversible.

Idempotent and resumable: an interval is a candidate only while none of its
stored prices carries a fractional part.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg

from ge500.api.client import WikiApiError
from ge500.ingest.common import RowParseError, parse_item_id, price, volume
from ge500.ingest.raw import store_raw
from ge500.ingest.runs import IngestRun
from ge500.ingest.timestamps import utc_now

log = logging.getLogger(__name__)

# First interval whose source averages carry decimals (probed 2026-10-18: the
# hourly 07:00Z interval of 2026-09-30 is the first with fractional prices).
DECIMALS_FROM = datetime(2026, 9, 30, 7, 0, tzinfo=timezone.utc)

TABLES = {
    "/5m": ("price_observations_5m", "five_min"),
    "/1h": ("price_observations_hourly", "hour"),
    "/24h": ("price_observations_daily", "day"),
}
LENGTHS = {"/5m": timedelta(minutes=5), "/1h": timedelta(hours=1), "/24h": timedelta(days=1)}
HALF = Decimal("0.5")


@dataclass
class RefineTotals:
    intervals: int = 0
    rows_updated: int = 0
    rows_identical: int = 0
    rows_mismatched: int = 0
    rows_missing_at_source: int = 0
    errors: int = 0


def candidate_intervals(conn: psycopg.Connection, endpoint: str,
                        since: datetime = DECIMALS_FROM,
                        until: datetime | None = None) -> list[datetime]:
    """Observed intervals ending after `since` and starting before `until` whose
    stored prices are all whole gp (a window that opened before the source had
    decimals but closed after still carries them)."""
    table, _ = TABLES[endpoint]
    since = since - LENGTHS[endpoint] + timedelta(microseconds=1)
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT interval_start FROM {table}
                WHERE provenance = 'observed' AND interval_start >= %s
                  AND (%s::timestamptz IS NULL OR interval_start < %s)
                GROUP BY interval_start
                HAVING bool_and(coalesce(avg_high_price = trunc(avg_high_price), true)
                                AND coalesce(avg_low_price = trunc(avg_low_price), true))
                ORDER BY interval_start""",
            (since, until, until))
        return [r[0] for r in cur.fetchall()]


def _same_price(stored, fresh) -> bool:
    if stored is None or fresh is None:
        return stored is None and fresh is None
    return abs(Decimal(stored) - Decimal(fresh)) <= HALF


def refine_interval(conn: psycopg.Connection, client, endpoint: str,
                    interval_start: datetime, totals: RefineTotals) -> None:
    table, method = TABLES[endpoint]
    resp = getattr(client, method)(interval_start)
    if resp.interval_start != interval_start:
        raise WikiApiError(f"{endpoint} answered {resp.interval_start} for {interval_start}")

    fresh = {}
    for key, obj in resp.data.items():
        try:
            fresh[parse_item_id(key)] = (
                price(obj, "avgHighPrice"), price(obj, "avgLowPrice"),
                volume(obj, "highPriceVolume"), volume(obj, "lowPriceVolume"))
        except (RowParseError, AttributeError):
            continue

    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT item_id, avg_high_price, avg_low_price,
                       high_price_volume, low_price_volume
                FROM {table}
                WHERE interval_start = %s AND provenance = 'observed'""",
            (interval_start,))
        stored = cur.fetchall()

        updates = []
        for item_id, high, low, vh, vl in stored:
            row = fresh.get(item_id)
            if row is None:
                totals.rows_missing_at_source += 1
                continue
            f_high, f_low, f_vh, f_vl = row
            if (vh, vl) != (f_vh, f_vl) or not (_same_price(high, f_high)
                                                 and _same_price(low, f_low)):
                totals.rows_mismatched += 1
                continue
            if (high, low) == (f_high, f_low):
                totals.rows_identical += 1
                continue
            updates.append((f_high, f_low, item_id, interval_start))

        if updates:
            cur.executemany(
                f"""UPDATE {table}
                    SET avg_high_price = %s, avg_low_price = %s, refined_at = now()
                    WHERE item_id = %s AND interval_start = %s
                      AND provenance = 'observed'""",
                updates)
            totals.rows_updated += len(updates)
        store_raw(conn, endpoint,
                  {"timestamp": int(interval_start.timestamp()), "api": "v2",
                   "purpose": "precision_refine"},
                  resp.raw)
    totals.intervals += 1


def refine(conn: psycopg.Connection, client, endpoints: list[str],
           since: datetime = DECIMALS_FROM, until: datetime | None = None,
           sleep_seconds: float = 1.0, limit: int | None = None,
           sleep=time.sleep) -> RefineTotals:
    totals = RefineTotals()
    until = until or utc_now() - timedelta(hours=2)
    for endpoint in endpoints:
        targets = candidate_intervals(conn, endpoint, since, until)
        if limit:
            targets = targets[:limit]
        log.info("refine %s: %d candidate interval(s) %s..%s", endpoint, len(targets),
                 targets[0] if targets else "-", targets[-1] if targets else "-")
        before = (totals.intervals, totals.rows_updated,
                  totals.rows_mismatched + totals.rows_missing_at_source)
        with IngestRun(conn, f"refine_precision_{endpoint.strip('/')}", endpoint=endpoint,
                       commits_as_it_goes=True) as run:
            errors = 0
            for n, interval in enumerate(targets):
                if n:
                    sleep(sleep_seconds)  # politeness: never hammer the community API
                try:
                    refine_interval(conn, client, endpoint, interval, totals)
                except WikiApiError as exc:
                    totals.errors += 1
                    errors += 1
                    log.warning("refine %s %s failed: %s", endpoint, interval, exc)
                    conn.rollback()
                    if errors >= 10 and errors > (n + 1) * 0.5:
                        raise
                    continue
                conn.commit()  # per-interval commit: interruption loses one interval
                run.rows_received = totals.intervals - before[0]
                run.rows_inserted = totals.rows_updated - before[1]
                run.rows_skipped = totals.rows_mismatched + totals.rows_missing_at_source - before[2]
                if (n + 1) % 100 == 0:
                    log.info("refine %s: %d/%d intervals, %d rows updated", endpoint,
                             n + 1, len(targets), totals.rows_updated)
    return totals
