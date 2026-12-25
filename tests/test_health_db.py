"""Health-check behavior against a controlled database state."""

from __future__ import annotations

from datetime import timedelta

import pytest

from ge500.health.checks import format_report, run_checks
from ge500.ingest.timestamps import HOUR, from_unix

pytestmark = pytest.mark.db

BASE = from_unix(1788897600)  # 2026-09-08 20:00Z


def seed(conn, hours, provenance="observed"):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (2, 'Cannonball')")
        for h in hours:
            cur.execute(
                """INSERT INTO price_observations_hourly
                   (item_id, interval_start, avg_high_price, avg_low_price,
                    high_price_volume, low_price_volume, provenance)
                   VALUES (2, %s, 100, 99, 10, 10, %s)""",
                (h, provenance))
    conn.commit()


def by_name(results):
    return {r.name: r for r in results}


def test_gap_detection_flags_missing_intervals(db_conn):
    hours = [BASE + HOUR * i for i in range(6)]
    del hours[3]  # hole at BASE+3h
    seed(db_conn, hours)
    now = BASE + HOUR * 6 + timedelta(minutes=10)  # last seeded hour just closed

    checks = by_name(run_checks(db_conn, now=now))
    assert not checks["hourly_gaps"].ok
    assert "1 missing" in checks["hourly_gaps"].detail
    assert checks["hourly_freshness"].ok


def test_no_gaps_reports_clean(db_conn):
    seed(db_conn, [BASE + HOUR * i for i in range(6)])
    now = BASE + HOUR * 6 + timedelta(minutes=10)
    checks = by_name(run_checks(db_conn, now=now))
    assert checks["hourly_gaps"].ok
    assert checks["hourly_freshness"].ok


def test_stale_collector_is_critical(db_conn):
    seed(db_conn, [BASE])
    now = BASE + HOUR * 30
    checks = by_name(run_checks(db_conn, now=now))
    assert not checks["hourly_freshness"].ok
    report, healthy = format_report(run_checks(db_conn, now=now))
    assert not healthy
    assert "UNHEALTHY" in report


def test_empty_database_is_unhealthy_not_crashing(db_conn):
    report, healthy = format_report(run_checks(db_conn))
    assert not healthy
    assert "no hourly observations yet" in report


def test_failed_runs_surface(db_conn):
    seed(db_conn, [BASE])
    with db_conn.cursor() as cur:
        cur.execute(
            """INSERT INTO pipeline_runs (job_name, status, started_at, finished_at, error)
               VALUES ('ingest_hourly', 'failure', now(), now(), 'boom')""")
    db_conn.commit()
    checks = by_name(run_checks(db_conn))
    assert not checks["pipeline_runs"].ok
    assert "1 failed" in checks["pipeline_runs"].detail


def seed_daily(conn, start, volumes):
    """One item, one /24h row per day from `start` with the given total volumes."""
    from datetime import datetime, timezone

    day0 = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (554, 'Fire rune') "
                    "ON CONFLICT DO NOTHING")
        for i, v in enumerate(volumes):
            cur.execute(
                """INSERT INTO price_observations_daily
                   (item_id, interval_start, avg_high_price, avg_low_price,
                    high_price_volume, low_price_volume)
                   VALUES (554, %s, 5, 4, %s, %s)""",
                (day0 + timedelta(days=i), v // 2, v - v // 2))
    conn.commit()
    return day0 + timedelta(days=len(volumes), hours=6)   # "now": last window closed


def test_source_panel_flags_an_unregistered_volume_shift(db_conn):
    from datetime import date

    now = seed_daily(db_conn, date(2026, 11, 1), [1000] * 30 + [2000] * 3)
    check = by_name(run_checks(db_conn, now=now))["source_panel"]
    assert not check.ok and not check.critical
    assert "x2.00" in check.detail and "source_panels.py" in check.detail


def test_source_panel_quiet_when_volume_is_steady(db_conn):
    from datetime import date

    now = seed_daily(db_conn, date(2026, 11, 1), [1000, 1100, 950] * 11)
    check = by_name(run_checks(db_conn, now=now))["source_panel"]
    assert check.ok and "jagex since 2026-09-30 12:25Z" in check.detail


def test_source_panel_does_not_alarm_on_the_registered_switch(db_conn):
    from datetime import date

    # 29 RuneLite days, the changeover day, then 3 Jagex days at ~2x
    now = seed_daily(db_conn, date(2026, 9, 1), [1000] * 29 + [1500] + [2000] * 3)
    check = by_name(run_checks(db_conn, now=now))["source_panel"]
    assert check.ok and "baseline still building" in check.detail


def test_a_backfilled_item_does_not_hide_an_uncollected_interval(db_conn):
    """A per-item backfill puts one item into hours nobody collected."""
    from ge500.jobs import _missing_intervals
    hours = [BASE + HOUR * i for i in range(3)]
    seed(db_conn, hours[:1], provenance="source_historical")
    with db_conn.cursor() as cur:
        cur.execute(
            """INSERT INTO price_observations_hourly
               (item_id, interval_start, avg_high_price, avg_low_price,
                high_price_volume, low_price_volume, provenance)
               VALUES (2, %s, 100, 99, 10, 10, 'observed')""", (hours[1],))
        # an hour whose rows were all there already still counts as collected
        cur.execute("""INSERT INTO pipeline_runs (job_name, target_interval, status)
                       VALUES ('ingest_hourly', %s, 'success')""", (hours[2],))
    db_conn.commit()
    assert _missing_intervals(db_conn, "price_observations_hourly", hours) == [hours[0]]


def test_an_old_gap_is_worse_than_a_new_one(db_conn):
    """Five days on, nothing will ever go back for that hour by itself."""
    hours = [BASE + HOUR * i for i in range(120)]
    del hours[3]
    seed(db_conn, hours)
    check = by_name(run_checks(db_conn, now=BASE + HOUR * 120 + timedelta(minutes=10)))["hourly_gaps"]
    assert not check.ok
    assert "1 missing" in check.detail and "1 too old to heal" in check.detail


def test_missing_days_are_reported(db_conn):
    from datetime import date
    now = seed_daily(db_conn, date(2026, 9, 1), [1000] * 20)
    assert by_name(run_checks(db_conn, now=now))["daily_gaps"].ok
    with db_conn.cursor() as cur:
        cur.execute("""DELETE FROM price_observations_daily
                       WHERE interval_start::date IN ('2026-09-04', '2026-09-18')""")
    db_conn.commit()
    check = by_name(run_checks(db_conn, now=now))["daily_gaps"]
    assert not check.ok
    assert "2 day(s)" in check.detail and "1 too old to heal" in check.detail
    assert "2026-09-04, 2026-09-18" in check.detail
