"""Composite unattended jobs.

`collect` is the single entry point the scheduler runs every hour. It is fully
idempotent and self-healing, which matters on a desktop machine that sleeps:

  1. ensure local PostgreSQL is up (when GE500_PG_BIN/PG_DATA are configured)
  2. refresh /mapping if the last success is older than 20h
  3. ingest the most recent completed hour from /1h and heal any missing hourly
     intervals in the trailing 72h (explicit timestamps, newest first)
  4. heal missing 5-minute intervals in the trailing 24h (/5m)
  5. ingest /latest snapshots (change-only)
  6. ingest any missing daily /24h windows in the trailing 7 days

Every step failing alone does not stop the others; the process exit code is
non-zero if anything failed. A lockfile prevents overlapping runs.
"""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

import psycopg

from ge500 import db
from ge500.api.client import WikiClient
from ge500.config import Config
from ge500.ingest.interval import TABLES, ingest_interval
from ge500.ingest.latest import ingest_latest
from ge500.ingest.mapping import ingest_mapping
from ge500.ingest.timestamps import (
    day_range, five_min_range, hour_range, prev_completed_5m, prev_completed_day,
    prev_completed_hour, utc_now,
)

log = logging.getLogger(__name__)

HEAL_WINDOW_HOURS = 72
# 5-minute bars exist for trading research; heal a day of them per run.
HEAL_WINDOW_5M_HOURS = 24
HEAL_WINDOW_DAYS = 7
MAPPING_REFRESH_AFTER = timedelta(hours=20)
POLITE_PAUSE_SECONDS = 1.0  # between successive healing calls


if sys.platform == "win32":
    import msvcrt

    def _lock(handle) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(handle) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(handle) -> None:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(handle) -> None:
        fcntl.flock(handle, fcntl.LOCK_UN)


@contextmanager
def collect_lock(home: Path, wait_seconds: float = 0.0):
    """One collect at a time (scheduler catch-up can double-fire).

    The operating system holds the lock for this process and drops it when the process ends, however it ends. So a
    run that was killed doesn't block the next one, and a run that takes hours never gets a second one beside it.
    The file stays where it is; only the lock on it means anything.
    """
    home.mkdir(parents=True, exist_ok=True)
    path = home / "collect.lock"
    give_up = time.monotonic() + wait_seconds
    with open(path, "a+b") as handle:
        while True:
            try:
                _lock(handle)
                break
            except OSError:
                left = give_up - time.monotonic()
                if left <= 0:
                    raise RuntimeError(f"another collect is running ({path}); skipping") from None
                time.sleep(min(5.0, left))
        try:
            yield
        finally:
            _unlock(handle)


def ensure_postgres(config: Config, wait_seconds: int = 30) -> None:
    """Start the local portable PostgreSQL if it is not accepting connections."""
    parsed = urlparse(config.require_database())
    host, port = parsed.hostname or "localhost", parsed.port or 5432
    if _port_open(host, port):
        return
    if not (config.pg_bin and config.pg_data):
        raise RuntimeError(
            f"PostgreSQL is not reachable at {host}:{port} and GE500_PG_BIN/GE500_PG_DATA "
            "are not set, so I cannot start it. Start your database and retry.")
    log.warning("PostgreSQL down at %s:%s; starting via pg_ctl", host, port)
    logfile = config.home / "logs" / "postgres.log"
    logfile.parent.mkdir(parents=True, exist_ok=True)
    # DEVNULL for all stdio: on Windows the postgres.exe grandchild inherits
    # pg_ctl's handles, and inherited pipes would keep this call (and anything
    # capturing our output) blocked for the server's whole lifetime.
    pg_ctl = Path(config.pg_bin) / ("pg_ctl.exe" if sys.platform == "win32" else "pg_ctl")
    subprocess.run(
        [str(pg_ctl), "start", "-D", config.pg_data,
         "-l", str(logfile), "-w", "-t", str(wait_seconds)],
        check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(wait_seconds):
        if _port_open(host, port):
            return
        time.sleep(1)
    raise RuntimeError("pg_ctl start returned but PostgreSQL never became reachable")


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def _missing_intervals(conn, table: str, expected: list) -> list:
    """Expected intervals the collector has not fetched yet.

    Rows alone do not show that: a per-item backfill (source_historical) can
    leave a handful of items in an interval nobody has fetched for the rest.
    What counts is a row the collector observed, or a run of it that succeeded.
    """
    job = next(job_name for t, job_name in TABLES.values() if t == table)
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT DISTINCT interval_start FROM {table}
                WHERE interval_start = ANY(%(at)s) AND provenance = 'observed'
                UNION
                SELECT target_interval FROM pipeline_runs
                WHERE job_name = %(job)s AND status = 'success'
                  AND target_interval = ANY(%(at)s)""",
            {"at": expected, "job": job},
        )
        present = {r[0] for r in cur.fetchall()}
    return [t for t in expected if t not in present]


def _last_success_age(conn, job_name: str):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT max(started_at) FROM pipeline_runs
               WHERE job_name = %s AND status = 'success'""", (job_name,))
        row = cur.fetchone()
    return None if row[0] is None else utc_now() - row[0]


def collect(config: Config, wait_seconds: float = 0.0) -> int:
    """Run one full collection cycle. Returns count of failed steps."""
    failures = 0
    with collect_lock(config.home, wait_seconds):
        ensure_postgres(config)
        client = WikiClient(config)
        conn = db.connect(config.require_database())
        try:
            now = utc_now()

            # mapping refresh (also first-run bootstrap)
            age = _last_success_age(conn, "ingest_mapping")
            if age is None or age > MAPPING_REFRESH_AFTER:
                failures += _step(lambda: ingest_mapping(conn, client), "mapping")

            # hourly: newest completed hour first, then heal the trailing window
            target = prev_completed_hour(now)
            expected = hour_range(target - timedelta(hours=HEAL_WINDOW_HOURS - 1), target)
            missing = _missing_intervals(conn, "price_observations_hourly", expected)
            if missing:
                log.info("hourly: %d interval(s) to fetch (newest %s)", len(missing), missing[-1])
            for n, interval in enumerate(reversed(missing)):  # newest first
                if n:
                    time.sleep(POLITE_PAUSE_SECONDS)
                failures += _step(
                    lambda i=interval: ingest_interval(conn, client, "/1h", i),
                    f"hourly {interval:%Y-%m-%d %H:%M}Z")

            # 5-minute bars: the resolution trading research needs
            target5 = prev_completed_5m(now)
            expected5 = five_min_range(
                target5 - timedelta(hours=HEAL_WINDOW_5M_HOURS), target5)
            missing5 = _missing_intervals(conn, "price_observations_5m", expected5)
            if missing5:
                log.info("5m: %d interval(s) to fetch (newest %s)", len(missing5), missing5[-1])
            for n, interval in enumerate(reversed(missing5)):
                if n:
                    time.sleep(POLITE_PAUSE_SECONDS)
                failures += _step(
                    lambda i=interval: ingest_interval(conn, client, "/5m", i),
                    f"5m {interval:%Y-%m-%d %H:%M}Z")

            # latest snapshots
            failures += _step(lambda: ingest_latest(conn, client), "latest")

            # daily: heal the trailing week of 24h windows
            day_target = prev_completed_day(now)
            expected_days = day_range(day_target - timedelta(days=HEAL_WINDOW_DAYS - 1), day_target)
            for n, interval in enumerate(reversed(_missing_intervals(
                    conn, "price_observations_daily", expected_days))):
                if n:
                    time.sleep(POLITE_PAUSE_SECONDS)
                failures += _step(
                    lambda i=interval: ingest_interval(conn, client, "/24h", i),
                    f"daily {interval:%Y-%m-%d}")
        finally:
            conn.close()
    if failures:
        log.error("collect finished with %d failed step(s)", failures)
    else:
        log.info("collect finished cleanly")
    return failures


def _step(fn, label: str) -> int:
    """Run one collect step; isolate its failure. Returns 1 on failure, 0 on success."""
    try:
        fn()
        return 0
    except KeyboardInterrupt:
        raise
    except Exception:
        log.exception("step failed: %s", label)
        return 1
