"""Integrity/health checks. CLI-facing for now; designed so each check returns a
structured result a future monitor can consume."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg

from ge500.ingest.timestamps import (day_range, floor_hour, hour_range, prev_completed_day, prev_completed_hour,
                                     utc_now)
from ge500.jobs import HEAL_WINDOW_DAYS, HEAL_WINDOW_HOURS
from ge500.source_panels import PANELS, TRANSITION, panel_of_day

# Source-change detector: median total unit volume of the last 3 completed daily
# windows vs the trailing 28 days of the SAME registered panel. Over the year
# before the 2026-09-30 switch this ratio stayed within 0.64..1.25; the switch
# pushed it to 1.64 on its second day and ~1.9 after.
SHIFT_RECENT_DAYS = 3
SHIFT_BASELINE_DAYS = 28
SHIFT_MIN_BASELINE = 14
SHIFT_BAND = (0.6, 1.5)


@dataclass
class CheckResult:
    name: str
    ok: bool
    critical: bool
    detail: str


DAILY_GAP_DAYS = 180          # how far back missing days are looked for


def _one(cur, sql: str, params=()) -> tuple:
    cur.execute(sql, params)
    return cur.fetchone()


def run_checks(conn: psycopg.Connection, now: datetime | None = None) -> list[CheckResult]:
    now = now or utc_now()
    results: list[CheckResult] = []
    cur = conn.cursor()

    # 1. connectivity (implicitly proven by every later check; keep explicit anyway)
    try:
        _one(cur, "SELECT 1")
        results.append(CheckResult("database", True, True, "connected"))
    except psycopg.Error as exc:
        return [CheckResult("database", False, True, f"cannot query: {exc}")]

    # 2. tracked items
    (items,) = _one(cur, "SELECT count(*) FROM items WHERE NOT is_stub")
    (stubs,) = _one(cur, "SELECT count(*) FROM items WHERE is_stub")
    results.append(CheckResult(
        "items", items >= 3000, False,
        f"{items} mapped items, {stubs} stubs awaiting mapping"))

    # 3. hourly freshness: how far behind is the collector?
    row = _one(cur, """SELECT max(interval_start) FROM price_observations_hourly
                       WHERE provenance = 'observed'""")
    latest_hour = row[0]
    expected = prev_completed_hour(now)
    if latest_hour is None:
        results.append(CheckResult("hourly_freshness", False, True, "no hourly observations yet"))
    else:
        behind = int((expected - latest_hour).total_seconds() // 3600)
        results.append(CheckResult(
            "hourly_freshness", behind <= 1, True,
            f"latest interval {latest_hour:%Y-%m-%d %H:%M}Z; {behind} completed hour(s) behind"))

    # 4. rows in the last hour / day. The collector never goes back further than HEAL_WINDOW_DAYS, and there is
    # an index on the interval but none on the time of ingestion.
    oldest = now - timedelta(days=HEAL_WINDOW_DAYS + 2)
    (rows_2h, rows_24h) = _one(cur, """SELECT count(*) FILTER (WHERE ingested_at > %s), count(*)
                                       FROM price_observations_hourly
                                       WHERE ingested_at > %s AND interval_start > %s""",
                               (now - timedelta(hours=2), now - timedelta(hours=24), oldest))
    results.append(CheckResult(
        "ingest_volume", rows_24h > 0, False,
        f"{rows_2h} hourly rows ingested last 2h, {rows_24h} last 24h"))

    # 5. gaps: expected vs present hourly intervals since collection began (last 7d)
    row = _one(cur, """SELECT min(interval_start) FROM price_observations_hourly
                       WHERE provenance = 'observed'""")
    first_observed = row[0]
    if first_observed is not None:
        window_start = max(first_observed, floor_hour(now) - timedelta(days=7))
        expected_hours = set(hour_range(window_start, prev_completed_hour(now)))
        cur.execute(
            """SELECT DISTINCT interval_start FROM price_observations_hourly
               WHERE interval_start >= %s""", (window_start,))
        present = {r[0] for r in cur.fetchall()}
        missing = sorted(expected_hours - present)
        # The collector goes back HEAL_WINDOW_HOURS by itself. What is older stays missing until somebody loads it,
        # so an old gap is the more serious one, not the one to stay quiet about.
        lost = [m for m in missing if m < prev_completed_hour(now) - timedelta(hours=HEAL_WINDOW_HOURS - 1)]
        detail = f"{len(missing)} missing hourly interval(s) in last 7d"
        if lost:
            detail += f", {len(lost)} too old to heal (load with `backfill timeseries --timestep 1h`)"
        if missing:
            shown = ", ".join(f"{m:%m-%d %H:%M}" for m in missing[:12])
            detail += f": {shown}" + (" ..." if len(missing) > 12 else "")
        results.append(CheckResult("hourly_gaps", not missing, False, detail))

        # 6. unusually thin intervals (possible partial/broken source responses)
        cur.execute(
            """WITH counts AS (
                   SELECT interval_start, count(*) AS n
                   FROM price_observations_hourly
                   WHERE interval_start >= %s GROUP BY interval_start)
               SELECT interval_start, n FROM counts
               WHERE n < 0.5 * (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY n) FROM counts)
               ORDER BY interval_start""", (window_start,))
        thin = cur.fetchall()
        detail = f"{len(thin)} interval(s) with <50% of median item count"
        if thin:
            detail += ": " + ", ".join(f"{t[0]:%m-%d %H:%M} ({t[1]})" for t in thin[:8])
        results.append(CheckResult("thin_intervals", not thin, False, detail))

    # 7. daily coverage: is yesterday's 24h observation in?
    row = _one(cur, "SELECT max(interval_start) FROM price_observations_daily")
    latest_day = row[0]
    results.append(CheckResult(
        "daily_freshness",
        latest_day is not None and (now - latest_day) < timedelta(hours=50),
        latest_day is not None and (now - latest_day) > timedelta(days=4),      # the index stands still by then
        "no daily observations yet" if latest_day is None
        else f"latest daily window opens {latest_day:%Y-%m-%d}"))

    (level_day,) = _one(cur, "SELECT max(date) FROM index_values")
    if level_day is not None:
        behind = (now.date() - level_day).days
        results.append(CheckResult("index_freshness", behind <= 2, behind > 4,
                                   f"index published up to {level_day:%Y-%m-%d}"))

    # Days without a single row in the last half year, since collection began. The collector goes back
    # HEAL_WINDOW_DAYS by itself. Asked day by day, because the index answers that and a DISTINCT reads it all.
    newest = prev_completed_day(now)
    cur.execute("""SELECT d, EXISTS (SELECT 1 FROM price_observations_daily p WHERE p.interval_start = d),
                             EXISTS (SELECT 1 FROM price_observations_daily p
                                     WHERE p.interval_start = d AND p.provenance = 'observed')
                   FROM unnest(%s::timestamptz[]) d ORDER BY d""",
                (day_range(newest - timedelta(days=DAILY_GAP_DAYS), newest),))
    asked = cur.fetchall()
    days = {d for d, _, observed in asked if observed}
    if days:
        gone = [d for d, there, _ in asked if d > min(days) and not there]
        lost = [d for d in gone if d < newest - timedelta(days=HEAL_WINDOW_DAYS - 1)]
        detail = f"{len(gone)} day(s) without any data since {min(days):%Y-%m-%d}"
        if lost:
            detail += f", {len(lost)} too old to heal (load with `backfill timeseries`)"
        if gone:
            detail += ": " + ", ".join(f"{d:%Y-%m-%d}" for d in gone[:12]) + (" ..." if len(gone) > 12 else "")
        results.append(CheckResult("daily_gaps", not gone, False, detail))

    # 8. snapshot freshness
    row = _one(cur, """SELECT max(x.fetched_at) FROM items i CROSS JOIN LATERAL
                           (SELECT s.fetched_at FROM latest_price_snapshots s WHERE s.item_id = i.item_id
                            ORDER BY s.fetched_at DESC LIMIT 1) x""")
    results.append(CheckResult(
        "latest_snapshots",
        row[0] is not None and (now - row[0]) < timedelta(hours=3),
        False,
        "no snapshots yet" if row[0] is None else f"most recent fetch {row[0]:%Y-%m-%d %H:%M}Z"))

    # 9. pipeline failures / crashed runs in the last 24h
    (failures,) = _one(cur, """SELECT count(*) FROM pipeline_runs
                               WHERE status = 'failure' AND started_at > %s""",
                       (now - timedelta(hours=24),))
    # A run that never ended was cut off. Old ones stay in the table, but are no news after a week.
    (crashed, newest_crash) = _one(cur, """SELECT count(*), max(started_at) FROM pipeline_runs
                                           WHERE status = 'running' AND started_at < %s AND started_at > %s""",
                                   (now - timedelta(hours=3), now - timedelta(days=7)))
    results.append(CheckResult(
        "pipeline_runs", failures == 0 and crashed == 0, False,
        f"{failures} failed run(s) in 24h, {crashed} cut off in the last 7 days"
        + (f" (last {newest_crash:%Y-%m-%d %H:%M}Z)" if crashed else "")))

    # 10. source panel: which population the feed measures, and whether volume
    #     has shifted in a way no registered panel change explains.
    results.append(_source_panel_check(cur, now))

    cur.close()
    return results


def _source_panel_check(cur, now: datetime) -> CheckResult:
    current = PANELS[-1]
    since = f"{current.code} since {current.starts_at:%Y-%m-%d %H:%M}Z" if current.starts_at         else current.code
    cur.execute(
        """SELECT (interval_start AT TIME ZONE 'UTC')::date AS d,
                  sum(high_price_volume + low_price_volume)::float8
           FROM price_observations_daily
           WHERE interval_start >= %s AND interval_start + interval '1 day' <= %s
             AND provenance IN ('observed', 'source_historical')
           GROUP BY 1 ORDER BY 1""",
        (now - timedelta(days=SHIFT_RECENT_DAYS + SHIFT_BASELINE_DAYS + 2), now))
    days = cur.fetchall()
    if len(days) < SHIFT_RECENT_DAYS:
        return CheckResult("source_panel", True, False, f"{since}; too few daily windows to compare")
    recent, older = days[-SHIFT_RECENT_DAYS:], days[:-SHIFT_RECENT_DAYS][-SHIFT_BASELINE_DAYS:]
    panel = panel_of_day(recent[-1][0])
    if panel == TRANSITION or any(panel_of_day(d) != panel for d, _ in recent):
        return CheckResult("source_panel", True, False, f"{since}; recent days span a registered change")
    baseline = sorted(v for d, v in older if panel_of_day(d) == panel)
    if len(baseline) < SHIFT_MIN_BASELINE:
        return CheckResult("source_panel", True, False,
                           f"{since}; same-panel baseline still building ({len(baseline)} days)")
    recent_med = sorted(v for _, v in recent)[SHIFT_RECENT_DAYS // 2]
    mid = len(baseline) // 2
    base_med = baseline[mid] if len(baseline) % 2 else (baseline[mid - 1] + baseline[mid]) / 2
    ratio = recent_med / base_med if base_med else float("inf")
    lo, hi = SHIFT_BAND
    if lo <= ratio <= hi:
        return CheckResult("source_panel", True, False,
                           f"{since}; daily volume x{ratio:.2f} vs same-panel trailing median")
    return CheckResult(
        "source_panel", False, False,
        f"{since}; daily unit volume x{ratio:.2f} vs trailing median (normal {lo}-{hi}) - "
        "possible unregistered source change: check RS:REALTIME and ge500/source_panels.py")


def format_report(results: list[CheckResult]) -> tuple[str, bool]:
    """Human-readable report; second element is overall health."""
    lines = ["GE500 collector health", "=" * 70]
    healthy = True
    for r in results:
        mark = "OK  " if r.ok else ("FAIL" if r.critical else "WARN")
        if not r.ok:
            healthy = healthy and not r.critical
        lines.append(f"[{mark}] {r.name:<18} {r.detail}")
    lines.append("=" * 70)
    lines.append("overall: " + ("HEALTHY" if healthy else "UNHEALTHY"))
    return "\n".join(lines), healthy
