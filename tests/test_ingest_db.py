"""Database-backed ingestion tests: idempotency, stubs, rollback, constraints.

Require GE500_TEST_DATABASE_URL (skipped otherwise). Never touch the live API.
"""

from __future__ import annotations

import json

import psycopg
import pytest

import ge500.ingest.interval as interval_mod
import ge500.ingest.mapping as mapping_mod
from ge500.api.client import IntervalPrices
from ge500.ingest.interval import ingest_interval
from ge500.ingest.latest import ingest_latest
from ge500.ingest.mapping import ingest_mapping
from ge500.ingest.timestamps import from_unix
from tests.conftest import FakeWikiClient, load_fixture

pytestmark = pytest.mark.db

INTERVAL = from_unix(1788897600)


def hourly_client() -> FakeWikiClient:
    parsed, raw = load_fixture("hourly_sample.json")
    resp = IntervalPrices(interval_start=from_unix(parsed["timestamp"]), data=parsed["data"], raw=raw)
    return FakeWikiClient(hour=resp)


def latest_client() -> FakeWikiClient:
    parsed, raw = load_fixture("latest_sample.json")
    return FakeWikiClient(latest=(parsed["data"], raw))


def mapping_client() -> FakeWikiClient:
    parsed, raw = load_fixture("mapping_sample.json")
    return FakeWikiClient(mapping=(parsed, raw))


def count(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()[0]


@pytest.fixture(autouse=True)
def small_mapping_ok(monkeypatch):
    monkeypatch.setattr(mapping_mod, "MIN_VALID_ENTRIES", 3)


# ---- hourly ---------------------------------------------------------------------

def test_hourly_ingest_and_idempotent_rerun(db_conn):
    run1 = ingest_interval(db_conn, hourly_client(), "/1h", INTERVAL)
    assert run1.rows_received == 7
    assert run1.rows_inserted == 7

    run2 = ingest_interval(db_conn, hourly_client(), "/1h", INTERVAL)
    assert run2.rows_inserted == 0
    assert run2.rows_skipped == 7
    assert count(db_conn, "SELECT count(*) FROM price_observations_hourly") == 7


def test_hourly_null_prices_and_decimal_averages_survive(db_conn):
    ingest_interval(db_conn, hourly_client(), "/1h", INTERVAL)
    with db_conn.cursor() as cur:
        cur.execute("""SELECT avg_high_price, avg_low_price, low_price_volume
                       FROM price_observations_hourly WHERE item_id = 202""")
        high, low, lvol = cur.fetchone()
        assert high == 8000000 and low is None and lvol == 0
        cur.execute("SELECT avg_high_price FROM price_observations_hourly WHERE item_id = 204")
        assert float(cur.fetchone()[0]) == pytest.approx(210.5)


def test_unknown_item_ids_create_stubs_not_data_loss(db_conn):
    ingest_interval(db_conn, hourly_client(), "/1h", INTERVAL)
    assert count(db_conn, "SELECT count(*) FROM items WHERE is_stub") == 7
    assert count(db_conn, "SELECT count(*) FROM price_observations_hourly") == 7


def test_mapping_upgrades_stub_items(db_conn):
    ingest_interval(db_conn, hourly_client(), "/1h", INTERVAL)
    ingest_mapping(db_conn, mapping_client())
    with db_conn.cursor() as cur:
        cur.execute("SELECT name, is_stub FROM items WHERE item_id = 102")
        name, is_stub = cur.fetchone()
    assert name == "Synthetic sword" and not is_stub


def test_malformed_hourly_entries_skipped_loudly_rest_kept(db_conn, caplog):
    parsed, _ = load_fixture("hourly_sample.json")
    parsed["data"]["not-an-id"] = {"avgHighPrice": 1}
    parsed["data"]["103"] = "garbage"
    raw = json.dumps(parsed).encode()
    client = FakeWikiClient(hour=IntervalPrices(from_unix(parsed["timestamp"]), parsed["data"], raw))
    run = ingest_interval(db_conn, client, "/1h", INTERVAL)
    assert run.rows_inserted == 6  # 7 originals - broken 103
    assert "malformed" in caplog.text
    assert count(db_conn, "SELECT count(*) FROM price_observations_hourly WHERE item_id = 103") == 0


def test_failure_mid_ingest_rolls_back_all_rows(db_conn, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(interval_mod, "store_raw", boom)
    with pytest.raises(RuntimeError):
        ingest_interval(db_conn, hourly_client(), "/1h", INTERVAL)

    # No partial price rows, and the failure is recorded.
    assert count(db_conn, "SELECT count(*) FROM price_observations_hourly") == 0
    with db_conn.cursor() as cur:
        cur.execute("SELECT status, error FROM pipeline_runs ORDER BY run_id DESC LIMIT 1")
        status, error = cur.fetchone()
    assert status == "failure" and "disk on fire" in error


def test_primary_key_rejects_duplicate_observation(db_conn):
    ingest_interval(db_conn, hourly_client(), "/1h", INTERVAL)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db_conn.cursor() as cur:
            cur.execute(
                """INSERT INTO price_observations_hourly (item_id, interval_start)
                   VALUES (104, %s)""", (INTERVAL,))
    db_conn.rollback()


def test_interval_mismatch_stores_under_source_timestamp(db_conn):
    client = hourly_client()
    requested = from_unix(1788894000)  # source will answer with 1788897600
    run = ingest_interval(db_conn, client, "/1h", requested)
    assert run.rows_inserted == 7
    assert count(db_conn,
                 "SELECT count(*) FROM price_observations_hourly WHERE interval_start = %s",
                 (INTERVAL,)) == 7


# ---- mapping --------------------------------------------------------------------

def test_mapping_update_and_removal_tracking(db_conn):
    ingest_mapping(db_conn, mapping_client())
    assert count(db_conn, "SELECT count(*) FROM items") == 5

    parsed, _ = load_fixture("mapping_sample.json")
    parsed = [e for e in parsed if e["id"] != 105]        # one item vanishes
    parsed[0] = dict(parsed[0], name="Synthetic amulet (t)")  # renamed
    parsed.append({"id": "bogus"})                          # malformed entry
    client = FakeWikiClient(mapping=(parsed, json.dumps(parsed).encode()))
    run = ingest_mapping(db_conn, client)
    assert run.rows_skipped == 1

    with db_conn.cursor() as cur:
        cur.execute("SELECT name FROM items WHERE item_id = 101")
        assert cur.fetchone()[0] == "Synthetic amulet (t)"
        cur.execute("SELECT removed_from_mapping_at FROM items WHERE item_id = 105")
        assert cur.fetchone()[0] is not None
        cur.execute("SELECT removed_from_mapping_at FROM items WHERE item_id = 102")
        assert cur.fetchone()[0] is None


def test_tiny_mapping_response_aborts_without_touching_items(db_conn, monkeypatch):
    ingest_mapping(db_conn, mapping_client())
    monkeypatch.setattr(mapping_mod, "MIN_VALID_ENTRIES", 3000)
    client = FakeWikiClient(mapping=([{"id": 1, "name": "lonely"}], b"[]"))
    with pytest.raises(ValueError):
        ingest_mapping(db_conn, client)
    assert count(db_conn, "SELECT count(*) FROM items WHERE removed_from_mapping_at IS NOT NULL") == 0


# ---- latest ---------------------------------------------------------------------

def test_latest_snapshots_deduplicate_unchanged_market(db_conn):
    run1 = ingest_latest(db_conn, latest_client())
    assert run1.rows_inserted == 5

    run2 = ingest_latest(db_conn, latest_client())
    assert run2.rows_inserted == 0
    assert run2.rows_skipped == 5

    parsed, _ = load_fixture("latest_sample.json")
    parsed["data"]["104"]["high"] = 253  # one item moved
    client = FakeWikiClient(latest=(parsed["data"], b""))
    run3 = ingest_latest(db_conn, client)
    assert run3.rows_inserted == 1
    assert count(db_conn, "SELECT count(*) FROM latest_price_snapshots") == 6
