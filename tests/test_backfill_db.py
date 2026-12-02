"""Backfill provenance and non-clobbering guarantees."""

from __future__ import annotations

import pytest

from ge500.api.client import IntervalPrices, Timeseries
from ge500.backfill.timeseries import backfill_timeseries
from ge500.ingest.interval import ingest_interval
from ge500.ingest.timestamps import from_unix
from tests.conftest import FakeWikiClient

pytestmark = pytest.mark.db

DAY0 = 1788652800  # 2026-09-05 00:00Z


def seed_item(conn, item_id=536, name="Dragon bones"):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (%s, %s)", (item_id, name))
    conn.commit()


def series(item_id, days=3):
    points = [
        {"timestamp": DAY0 + 86400 * i, "avgHighPrice": 3000 + i, "avgLowPrice": 2990 + i,
         "highPriceVolume": 1000, "lowPriceVolume": 900}
        for i in range(days)
    ]
    return Timeseries(item_id=item_id, points=points, raw=b"{}")


def test_backfill_marks_source_historical_and_is_idempotent(db_conn):
    seed_item(db_conn)
    client = FakeWikiClient(timeseries={536: series(536)})
    run = backfill_timeseries(db_conn, client, sleep=lambda s: None)
    assert run.rows_inserted == 3

    with db_conn.cursor() as cur:
        cur.execute("SELECT DISTINCT provenance FROM price_observations_daily")
        assert cur.fetchall() == [("source_historical",)]

    rerun = backfill_timeseries(db_conn, FakeWikiClient(timeseries={536: series(536)}),
                                sleep=lambda s: None, include_covered=True)
    assert rerun.rows_inserted == 0


def test_backfill_never_overwrites_observed_rows(db_conn):
    seed_item(db_conn)
    observed = IntervalPrices(
        interval_start=from_unix(DAY0),
        data={"536": {"avgHighPrice": 9999, "avgLowPrice": 9998,
                      "highPriceVolume": 5, "lowPriceVolume": 5}},
        raw=b"{}")
    ingest_interval(db_conn, FakeWikiClient(day=observed), "/24h", from_unix(DAY0))

    backfill_timeseries(db_conn, FakeWikiClient(timeseries={536: series(536)}),
                        sleep=lambda s: None, include_covered=True)

    with db_conn.cursor() as cur:
        cur.execute("""SELECT avg_high_price, provenance FROM price_observations_daily
                       WHERE item_id = 536 AND interval_start = %s""", (from_unix(DAY0),))
        price, provenance = cur.fetchone()
    assert price == 9999 and provenance == "observed"


def test_backfill_skips_malformed_points_keeps_rest(db_conn):
    seed_item(db_conn)
    s = series(536)
    s.points[1] = {"timestamp": "not-a-number"}
    run = backfill_timeseries(db_conn, FakeWikiClient(timeseries={536: s}), sleep=lambda s: None)
    assert run.rows_inserted == 2


def test_backfill_refuses_a_series_whose_step_does_not_match_the_table(db_conn):
    seed_item(db_conn)
    s = series(536)
    s.timestep = 3600  # the source answered hourly points to a daily request
    run = backfill_timeseries(db_conn, FakeWikiClient(timeseries={536: s}), sleep=lambda s: None)
    assert run.rows_inserted == 0
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM price_observations_daily")
        assert cur.fetchone()[0] == 0


def test_backfill_drops_the_still_open_interval(db_conn):
    from ge500.ingest.timestamps import floor_day, utc_now

    seed_item(db_conn)
    today = int(floor_day(utc_now()).timestamp())
    points = [{"timestamp": today - 86400 * k, "avgHighPrice": 3000, "avgLowPrice": 2990,
               "highPriceVolume": 10, "lowPriceVolume": 9} for k in (2, 1, 0)]
    s = Timeseries(item_id=536, points=points, raw=b"{}", timestep=86400)
    run = backfill_timeseries(db_conn, FakeWikiClient(timeseries={536: s}), sleep=lambda s: None)
    assert run.rows_inserted == 2   # today's window is still open at the source
    with db_conn.cursor() as cur:
        cur.execute("SELECT max(interval_start) FROM price_observations_daily")
        assert cur.fetchone()[0] == from_unix(today - 86400)
