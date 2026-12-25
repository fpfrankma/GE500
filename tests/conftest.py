from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

from ge500.config import PROJECT_ROOT, Config

FIXTURES = Path(__file__).parent / "fixtures"

load_dotenv(PROJECT_ROOT / ".env")
TEST_DB_URL = os.environ.get("GE500_TEST_DATABASE_URL")


def _require_test_database(url: str) -> None:
    """db_conn drops and recreates the public schema, so it only ever runs
    against a database whose name says it is disposable."""
    from psycopg.conninfo import conninfo_to_dict

    name = str(conninfo_to_dict(url).get("dbname") or "")       # as the server will be asked for it
    if not name.endswith("_test"):
        pytest.exit(f"GE500_TEST_DATABASE_URL must name a *_test database (got {name!r}); "
                    "the DB tests drop its public schema", returncode=2)


def research_db_url() -> str:
    """Read-only regression tests of the published research findings need a
    database that `analytics derive` + `publish run` have filled from real
    history. They never write to it. Skipped unless GE500_RESEARCH_DATABASE_URL
    is set."""
    url = os.environ.get("GE500_RESEARCH_DATABASE_URL")
    if not url:
        pytest.skip("GE500_RESEARCH_DATABASE_URL not set (needs a database with published data)")
    return url


def load_fixture(name: str):
    raw = (FIXTURES / name).read_bytes()
    return json.loads(raw), raw


@pytest.fixture
def config(tmp_path) -> Config:
    return Config(
        database_url=TEST_DB_URL or "",
        contact="test-suite@example.invalid",
        backoff_base=0.0,
        home=tmp_path / "ge500-home",
    )


class FakeWikiClient:
    """Duck-typed stand-in for WikiClient. Attributes hold canned responses."""

    def __init__(self, mapping=None, hour=None, day=None, latest=None, timeseries=None,
                 five_min=None):
        self._mapping = mapping
        self._hour = hour
        self._day = day
        self._five_min = five_min
        self._latest = latest
        self._timeseries = timeseries or {}
        self.calls = []

    def mapping(self):
        self.calls.append("mapping")
        return self._mapping

    def hour(self, interval_start):
        self.calls.append(("hour", interval_start))
        return self._hour

    def five_min(self, interval_start):
        self.calls.append(("five_min", interval_start))
        return self._five_min

    def day(self, interval_start):
        self.calls.append(("day", interval_start))
        return self._day

    def latest(self):
        self.calls.append("latest")
        return self._latest

    def timeseries(self, item_id, lookback="1y"):
        self.calls.append(("timeseries", item_id, lookback))
        return self._timeseries[item_id]


@pytest.fixture
def db_conn():
    """Fresh schema in the test database for each test."""
    if not TEST_DB_URL:
        pytest.skip("GE500_TEST_DATABASE_URL not set")
    _require_test_database(TEST_DB_URL)
    import psycopg

    from ge500.db.migrate import apply_migrations

    # UTC session, exactly as ge500.db.connect opens one: a test run must not
    # depend on the database server's or the machine's local timezone.
    conn = psycopg.connect(TEST_DB_URL, options="-c TimeZone=UTC")
    assert conn.info.dbname.endswith("_test")
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    conn.commit()
    apply_migrations(conn)
    yield conn
    conn.close()
