"""Odd answers from the source, and what the run log and the health report say about them."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import requests

from ge500.api.client import IntervalPrices, WikiClient
from ge500.backfill.weirdgloop import fetch_item
from ge500.config import Config, ConfigError
from ge500.health.checks import run_checks
from ge500.ingest import common
from ge500.ingest.interval import ingest_interval
from ge500.ingest.runs import IngestRun
from ge500.ingest.timestamps import floor_hour, utc_now
from ge500.jobs import _missing_intervals
from tests.conftest import FakeWikiClient, _require_test_database

HOUR = timedelta(hours=1)
OK = {"avgHighPrice": 10, "avgLowPrice": 9, "highPriceVolume": 5, "lowPriceVolume": 5}


def answer(start, data):
    return FakeWikiClient(hour=IntervalPrices(interval_start=start, data=data, raw=b"{}"))


def rows(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


# --------------------------------------------------------------- single fields

@pytest.mark.parametrize("bad", [0, -5, float("nan"), float("inf"), Decimal("-Infinity"), Decimal("NaN"), "7", True])
def test_what_is_not_a_price(bad):
    with pytest.raises(common.RowParseError):
        common.price({"p": bad}, "p")
    assert common.price({"p": Decimal("0.5")}, "p") == Decimal("0.5") and common.price({}, "p") is None


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), 2**63])
def test_what_is_not_a_volume(bad):
    with pytest.raises(common.RowParseError):
        common.volume({"v": bad}, "v")
    assert common.volume({"v": 2**63 - 1}, "v") == 2**63 - 1


def test_item_ids_fit_their_column():
    assert common.parse_item_id("2147483647") == 2**31 - 1
    for bad in (2**31, 0, "x"):
        with pytest.raises(common.RowParseError):
            common.parse_item_id(bad)


@pytest.mark.db
def test_one_bad_entry_does_not_cost_the_interval(db_conn):
    start = floor_hour(utc_now()) - 3 * HOUR
    data = {"2": OK, "4": {**OK, "highPriceVolume": float("nan")}, "6": {**OK, "avgHighPrice": -1},
            "8": {**OK, "highPriceVolume": 2**70}, str(2**40): OK}
    run = ingest_interval(db_conn, answer(start, data), "/1h", start)
    assert (run.rows_received, run.rows_inserted, run.rows_skipped) == (5, 1, 4)


@pytest.mark.db
def test_a_price_above_the_32_bit_range_is_stored(db_conn):
    start = floor_hour(utc_now()) - 3 * HOUR
    ingest_interval(db_conn, answer(start, {"2": {**OK, "avgHighPrice": 3_000_000_000}}), "/1h", start)
    assert rows(db_conn, "SELECT avg_high_price::bigint FROM price_observations_hourly") == [(3_000_000_000,)]


# ------------------------------------------------------------------ connection

class Dropping:
    """A session whose first answers break off in the middle of the body."""

    def __init__(self, drops, body):
        self.headers, self.drops, self.body, self.calls = {}, drops, body, 0

    def get(self, *a, **k):
        self.calls += 1
        if self.calls <= self.drops:
            raise requests.exceptions.ChunkedEncodingError("Connection broken")
        r = requests.Response()
        r.status_code, r._content = 200, self.body
        return r


def config(tmp_path, **more):
    return Config(**{**{f: None for f in Config.__dataclass_fields__}, "home": tmp_path, "contact": "me@somewhere.net", "api_base": "http://x",
                     "http_timeout": 1, "max_retries": 2, "backoff_base": 0.0, **more})


def test_a_connection_that_drops_mid_body_is_tried_again(tmp_path):
    session, waits = Dropping(2, b'{"data": {"2": {}}}'), []
    assert WikiClient(config(tmp_path, backoff_base=1.5), session, sleep=waits.append).latest()[0] == {"2": {}}
    assert session.calls == 3 and waits == [1.5, 3.0]
    session = Dropping(1, b'{"2": []}')
    assert fetch_item(config(tmp_path), session, 2) == [] and session.calls == 2


def test_the_example_contact_is_not_a_contact(tmp_path):
    for contact in (None, "you@example.com"):
        with pytest.raises(ConfigError, match="GE500_CONTACT"):
            config(tmp_path, contact=contact).user_agent
    assert "me@somewhere.net" in config(tmp_path).user_agent


# ------------------------------------------------------------------- intervals

@pytest.mark.db
def test_an_hour_that_is_not_over_is_refused(db_conn):
    start = floor_hour(utc_now())
    with pytest.raises(ValueError, match="isn't over"):
        ingest_interval(db_conn, answer(start, {"2": OK}), "/1h", start)
    with pytest.raises(ValueError, match="isn't over"):
        ingest_interval(db_conn, answer(start, {"2": OK}), "/1h", start - HOUR)
    assert rows(db_conn, "SELECT count(*) FROM price_observations_hourly") == [(0,)]


@pytest.mark.db
def test_another_interval_than_asked_for_leaves_the_gap_open(db_conn):
    asked = floor_hour(utc_now()) - 4 * HOUR
    came = asked - HOUR
    ingest_interval(db_conn, answer(came, {"2": OK}), "/1h", asked)
    assert _missing_intervals(db_conn, "price_observations_hourly", [came, asked]) == [asked]


@pytest.mark.db
def test_an_hour_the_source_has_nothing_for_is_asked_for_only_so_long(db_conn):
    recent, old = floor_hour(utc_now()) - 2 * HOUR, floor_hour(utc_now()) - 9 * HOUR
    with pytest.raises(ValueError, match="zero parseable"):
        ingest_interval(db_conn, answer(recent, {}), "/1h", recent)
    assert ingest_interval(db_conn, answer(old, {}), "/1h", old).rows_inserted == 0
    assert _missing_intervals(db_conn, "price_observations_hourly", [old, recent]) == [recent]


# --------------------------------------------------------------------- run log

@pytest.mark.db
@pytest.mark.parametrize("as_it_goes,stored", [(True, 7), (False, 0)])
def test_a_failed_run_says_what_it_had_stored(db_conn, as_it_goes, stored):
    with pytest.raises(RuntimeError):
        with IngestRun(db_conn, "job", commits_as_it_goes=as_it_goes) as run:
            run.rows_inserted = 7
            raise RuntimeError("cut off")
    assert rows(db_conn, "SELECT status, rows_inserted FROM pipeline_runs") == [("failure", stored)]


@pytest.mark.db
def test_a_run_knows_how_long_it_took(db_conn):
    with IngestRun(db_conn, "job"):
        rows(db_conn, "SELECT 1, pg_sleep(0.3)")
    ((took,),) = rows(db_conn, "SELECT finished_at - started_at FROM pipeline_runs")
    assert took >= timedelta(seconds=0.25)


# ---------------------------------------------------------------------- health

def health(conn, now):
    return {c.name: c for c in run_checks(conn, now)}


@pytest.mark.db
def test_a_full_week_has_no_missing_hour(db_conn):
    now = datetime(2026, 12, 20, 10, 40, tzinfo=timezone.utc)
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (2, 'Cannonball')")
        cur.execute("""INSERT INTO price_observations_hourly (item_id, interval_start, avg_high_price, provenance)
                       SELECT 2, t, 10, 'observed' FROM generate_series(%s::timestamptz, %s, interval '1 hour') t""",
                    (now.replace(minute=0) - timedelta(days=20), now.replace(minute=0) - HOUR))
    assert health(db_conn, now)["hourly_gaps"].ok
    with db_conn.cursor() as cur:
        cur.execute("DELETE FROM price_observations_hourly WHERE interval_start = %s", (now.replace(minute=0) - timedelta(days=7),))
    assert not health(db_conn, now)["hourly_gaps"].ok


@pytest.mark.db
def test_an_old_crash_is_no_news(db_conn):
    now = utc_now()
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO pipeline_runs (job_name, started_at, status) VALUES ('job', %s, 'running')", (now - timedelta(days=8),))
    assert health(db_conn, now)["pipeline_runs"].ok
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO pipeline_runs (job_name, started_at, status) VALUES ('job', %s, 'running')", (now - timedelta(days=2),))
    c = health(db_conn, now)["pipeline_runs"]
    assert not c.ok and "1 cut off" in c.detail and f"{now - timedelta(days=2):%Y-%m-%d %H:%M}" in c.detail


@pytest.mark.db
def test_a_dead_daily_feed_is_not_healthy(db_conn):
    now = datetime(2026, 12, 20, 10, 40, tzinfo=timezone.utc)
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (2, 'Cannonball')")
        cur.execute("""INSERT INTO price_observations_daily (item_id, interval_start, avg_high_price, provenance)
                       VALUES (2, '2026-12-17T00:00Z', 10, 'observed')""")
    c = health(db_conn, now)["daily_freshness"]
    assert not c.ok and not c.critical                          # late, but a retry can still mend it
    c = health(db_conn, now + timedelta(days=2))["daily_freshness"]
    assert not c.ok and c.critical


# ----------------------------------------------------------------------- guard

@pytest.mark.parametrize("url", ["dbname=ge500 host=localhost user=ge500_test", "postgresql://a:b@localhost/ge500_test?dbname=ge500",
                                 "postgresql://a:b@localhost/ge500", "host=localhost"])
def test_the_guard_reads_the_url_as_the_server_does(url):
    with pytest.raises(pytest.exit.Exception):
        _require_test_database(url)
    _require_test_database("postgresql://a:b@localhost/ge500_test")
