"""Backfill multi-year daily history from the Weirdgloop exchange API
(api.weirdgloop.org, the wiki's own GE database — official guide prices).

Contract (verified 2026-09-08):
  GET /exchange/history/osrs/all?id=<id>
    -> {"<id>": [{"id","price","volume"(nullable),"timestamp"(ms)}, ...]}
       daily points back to ~2015; recent timestamps are 'as of' clock times,
       so each is floored to its UTC date.

This is a DIFFERENT source from the wiki real-time feed (guide price vs
instant-buy/sell averages). Rows land in daily_prices_weirdgloop only; any
comparison or splicing with wiki-derived data must be explicit.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

import psycopg
import requests

from ge500.api.client import MalformedResponseError, WikiApiError
from ge500.config import Config
from ge500.ingest.runs import IngestRun

log = logging.getLogger(__name__)

BASE = "https://api.weirdgloop.org/exchange/history/osrs/all"


def fetch_item(config: Config, session: requests.Session, item_id: int) -> list[dict]:
    for attempt in range(config.max_retries + 1):
        if attempt:
            time.sleep(config.backoff_base * (2 ** (attempt - 1)))
        try:
            resp = session.get(BASE, params={"id": item_id}, timeout=config.http_timeout)
        except (requests.Timeout, requests.ConnectionError) as exc:
            last = exc
            continue
        if resp.status_code in (429, 500, 502, 503, 504):
            last = WikiApiError(f"HTTP {resp.status_code}")
            continue
        if resp.status_code != 200:
            raise WikiApiError(f"weirdgloop HTTP {resp.status_code} for {item_id}")
        data = resp.json()
        points = data.get(str(item_id))
        if not isinstance(points, list):
            raise MalformedResponseError(f"weirdgloop: no list for {item_id}")
        return points
    raise WikiApiError(f"weirdgloop: giving up on {item_id}: {last}")


def backfill_weirdgloop(
    conn: psycopg.Connection,
    config: Config,
    item_ids: list[int] | None = None,
    limit: int | None = None,
    sleep_seconds: float = 1.0,
) -> IngestRun:
    session = requests.Session()
    session.headers["User-Agent"] = config.user_agent

    with conn.cursor() as cur:
        if item_ids:
            targets = sorted(set(item_ids))
        else:
            cur.execute(
                """SELECT i.item_id FROM items i
                   LEFT JOIN (SELECT item_id, count(*) n FROM daily_prices_weirdgloop
                              GROUP BY item_id) w USING (item_id)
                   LEFT JOIN (SELECT item_id,
                              sum(coalesce(avg_high_price*high_price_volume,0)
                                  + coalesce(avg_low_price*low_price_volume,0)) tv
                              FROM price_observations_daily WHERE provenance='observed'
                              GROUP BY item_id) t USING (item_id)
                   WHERE NOT i.is_stub AND i.removed_from_mapping_at IS NULL
                     AND coalesce(w.n, 0) < 100          -- resume: skip covered items
                   ORDER BY t.tv DESC NULLS LAST, i.item_id"""
            )
            targets = [r[0] for r in cur.fetchall()]
    if limit:
        targets = targets[:limit]
    log.info("weirdgloop backfill: %d item(s), %.1fs pacing", len(targets), sleep_seconds)

    with IngestRun(conn, "backfill_weirdgloop", endpoint="weirdgloop:/exchange/history/osrs/all") as run:
        errors = 0
        for n, item_id in enumerate(targets):
            if n:
                time.sleep(sleep_seconds)
            try:
                points = fetch_item(config, session, item_id)
            except (WikiApiError, MalformedResponseError, ValueError) as exc:
                errors += 1
                log.warning("weirdgloop %s failed: %s", item_id, exc)
                if errors >= 10 and errors > n * 0.5:
                    raise
                continue
            rows, bad = [], 0
            for p in points:
                try:
                    ts = int(p["timestamp"]) / 1000.0
                    d = datetime.fromtimestamp(ts, tz=timezone.utc).date()
                    price = p["price"]
                    if not isinstance(price, (int, float)):
                        raise ValueError("non-numeric price")
                    vol = p.get("volume")
                    rows.append((item_id, d, price, int(vol) if vol is not None else None))
                except (KeyError, TypeError, ValueError):
                    bad += 1
            run.rows_received += len(points)
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO daily_prices_weirdgloop (item_id, date, price, volume)
                       VALUES (%s, %s, %s, %s)
                       ON CONFLICT (item_id, date) DO NOTHING""",
                    rows,
                )
                inserted = cur.rowcount if cur.rowcount >= 0 else len(rows)
            run.rows_inserted += inserted
            run.rows_skipped += len(rows) - inserted + bad
            conn.commit()
            if (n + 1) % 100 == 0:
                log.info("weirdgloop progress: %d/%d items", n + 1, len(targets))
    return run
