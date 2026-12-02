"""Precision refinement: an observed row may only gain the decimals of the SAME
observation, never different data."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from ge500.api.client import IntervalPrices
from ge500.backfill.refine import candidate_intervals, refine
from ge500.ingest.interval import ingest_interval
from tests.conftest import FakeWikiClient

pytestmark = pytest.mark.db

HOUR = datetime(2026, 10, 1, 14, 0, tzinfo=timezone.utc)


def seed(conn):
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO items (item_id, name) VALUES (%s, %s)",
                        [(554, "Fire rune"), (556, "Air rune"), (560, "Death rune"),
                         (565, "Blood rune")])
    conn.commit()
    v1 = IntervalPrices(interval_start=HOUR, raw=b"{}", data={
        "554": {"avgHighPrice": 5, "highPriceVolume": 100, "avgLowPrice": 4, "lowPriceVolume": 80},
        "556": {"avgHighPrice": 5, "highPriceVolume": 50, "avgLowPrice": None, "lowPriceVolume": 0},
        "560": {"avgHighPrice": 200, "highPriceVolume": 10, "avgLowPrice": 198, "lowPriceVolume": 9},
        "565": {"avgHighPrice": 300, "highPriceVolume": 7, "avgLowPrice": 296, "lowPriceVolume": 3},
    })
    ingest_interval(conn, FakeWikiClient(hour=v1), "/1h", HOUR)


def v2_response():
    return IntervalPrices(interval_start=HOUR, raw=b'{"v2": true}', data={
        # same observation, decimals restored
        "554": {"avgHighPrice": Decimal("4.56"), "highPriceVolume": 100,
                "avgLowPrice": Decimal("4.1"), "lowPriceVolume": 80},
        "556": {"avgHighPrice": Decimal("5.33"), "highPriceVolume": 50,
                "avgLowPrice": None, "lowPriceVolume": 0},
        # a late trade arrived at the source: different observation, must not be touched
        "560": {"avgHighPrice": Decimal("200.4"), "highPriceVolume": 11,
                "avgLowPrice": Decimal("198.2"), "lowPriceVolume": 9},
        # price no longer rounds to what we stored: different observation
        "565": {"avgHighPrice": Decimal("301.2"), "highPriceVolume": 7,
                "avgLowPrice": Decimal("296"), "lowPriceVolume": 3},
    })


def rows(conn):
    with conn.cursor() as cur:
        cur.execute("""SELECT item_id, avg_high_price, avg_low_price, refined_at IS NOT NULL
                       FROM price_observations_hourly ORDER BY item_id""")
        return {r[0]: r[1:] for r in cur.fetchall()}


def test_refine_restores_decimals_only_for_identical_observations(db_conn):
    seed(db_conn)
    totals = refine(db_conn, FakeWikiClient(hour=v2_response()), ["/1h"],
                    until=datetime(2026, 10, 2, tzinfo=timezone.utc), sleep=lambda s: None)
    got = rows(db_conn)
    assert got[554] == (Decimal("4.56"), Decimal("4.1"), True)
    assert got[556] == (Decimal("5.33"), None, True)
    assert got[560] == (Decimal("200"), Decimal("198"), False)   # volume changed
    assert got[565] == (Decimal("300"), Decimal("296"), False)   # off by more than rounding
    assert (totals.rows_updated, totals.rows_mismatched) == (2, 2)

    with db_conn.cursor() as cur:
        cur.execute("""SELECT count(*) FROM raw_payloads
                       WHERE params->>'purpose' = 'precision_refine'""")
        assert cur.fetchone()[0] == 1          # the v2 evidence is archived
        cur.execute("SELECT DISTINCT provenance FROM price_observations_hourly")
        assert cur.fetchall() == [("observed",)]


def test_refine_is_idempotent(db_conn):
    seed(db_conn)
    until = datetime(2026, 10, 2, tzinfo=timezone.utc)
    assert candidate_intervals(db_conn, "/1h", until=until) == [HOUR]
    refine(db_conn, FakeWikiClient(hour=v2_response()), ["/1h"], until=until,
           sleep=lambda s: None)
    assert candidate_intervals(db_conn, "/1h", until=until) == []   # now carries decimals


def test_refine_ignores_intervals_before_the_source_had_decimals(db_conn):
    seed(db_conn)
    late = datetime(2026, 10, 2, tzinfo=timezone.utc)
    assert candidate_intervals(db_conn, "/1h", since=late) == []


def test_daily_window_that_closes_after_decimals_began_is_a_candidate(db_conn):
    from ge500.backfill.refine import DECIMALS_FROM

    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (554, 'Fire rune')")
        for day in (DECIMALS_FROM.replace(hour=0) - timedelta(days=1), DECIMALS_FROM.replace(hour=0)):
            cur.execute("""INSERT INTO price_observations_daily
                           (item_id, interval_start, avg_high_price, avg_low_price)
                           VALUES (554, %s, 5, 4)""", (day,))
    db_conn.commit()
    got = candidate_intervals(db_conn, "/24h", until=datetime(2026, 10, 2, tzinfo=timezone.utc))
    assert got == [DECIMALS_FROM.replace(hour=0)]   # 2026-09-30 window, not 09-29
