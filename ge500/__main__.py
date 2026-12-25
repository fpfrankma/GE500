"""GE500 collector CLI.

  python -m ge500 db init                 apply schema migrations
  python -m ge500 ingest mapping          refresh item metadata
  python -m ge500 ingest hourly [--interval 2026-09-08T14:00]
  python -m ge500 ingest daily  [--interval 2026-09-07]
  python -m ge500 ingest latest           change-only /latest snapshots
  python -m ge500 run collect             full self-healing cycle (what the scheduler runs)
  python -m ge500 backfill timeseries [--timestep 24h] [--limit N] [--ids 4151,2]
  python -m ge500 health                  integrity report (exit 1 when unhealthy)
  python -m ge500 source panels           the source-panel registry (RuneLite -> Jagex, 2026-09-30)
  python -m ge500 source report           measure what the 2026-09-30 switch did to the data
  python -m ge500 source refine [--endpoints 1h,24h,5m]   give v1-rounded rows v2's decimals
  python -m ge500 flip screen             quoted vs persistent vs backtested margins
  python -m ge500 flip validate           walk-forward test of the flipping strategy
  python -m ge500 flip basket --capital 30e6   which slots to actually work
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone

from ge500 import db, jobs
from ge500.api.client import WikiClient
from ge500.config import ConfigError, load_config
from ge500.log import setup_logging

log = logging.getLogger("ge500")


def _parse_interval(value: str | None, kind: str) -> datetime | None:
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise SystemExit(f"--interval is not a date and time: {value}") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    from ge500.ingest.timestamps import floor_5m, floor_day, floor_hour

    floored = {"5-minute": floor_5m, "hourly": floor_hour, "daily": floor_day}[kind](dt)
    if floored != dt:
        raise SystemExit(f"--interval must be a {kind} boundary in UTC (got {value})")
    return dt


def _classify(conn) -> tuple[int, int]:
    """Sort every item into its sector and list the structural exclusions, from the rules in this repository."""
    import pandas as pd

    from ge500.sectors.classify import classify_all, store
    from ge500.sectors.exclusions import apply_exclusions

    n = store(conn, classify_all(pd.read_sql("SELECT item_id, name FROM items", conn)))
    n_ex = apply_exclusions(conn)
    conn.commit()
    return n, n_ex


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ge500", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_db = sub.add_parser("db", help="database administration")
    p_db.add_argument("action", choices=["init"])

    p_ingest = sub.add_parser("ingest", help="run one ingestion step")
    p_ingest.add_argument("what", choices=["mapping", "hourly", "daily", "latest", "fivemin"])
    p_ingest.add_argument("--interval", help="explicit UTC interval start (ISO), e.g. 2026-09-08T14:00")

    p_run = sub.add_parser("run", help="composite jobs")
    p_run.add_argument("what", choices=["collect"])
    p_run.add_argument("--wait", type=float, default=0.0, metavar="SECONDS",
                       help="wait this long for another collect to finish instead of skipping")

    p_back = sub.add_parser("backfill", help="bulk-load source history (provenance=source_historical)")
    p_back.add_argument("what", choices=["timeseries", "weirdgloop", "fivemin"])
    p_back.add_argument("--hours", type=int, default=168,
                        help="fivemin: how many hours back to backfill")
    p_back.add_argument("--timestep", default="24h", choices=["24h", "1h"])
    p_back.add_argument("--limit", type=int, help="max items to fetch this run")
    p_back.add_argument("--ids", help="comma-separated item ids (default: all mapped items)")
    p_back.add_argument("--sleep", type=float, default=1.0, help="seconds between requests")
    p_back.add_argument("--include-covered", action="store_true",
                        help="re-fetch items that already have near-complete coverage")

    p_ana = sub.add_parser("analytics", help="derived analytics layer")
    p_ana.add_argument("what", choices=["derive", "characterize"])

    p_idx = sub.add_parser("index", help="index lab")
    p_idx.add_argument("what", choices=["compare"])

    p_sec = sub.add_parser("sectors", help="sector classification")
    p_sec.add_argument("what", choices=["classify", "report"])

    p_meth = sub.add_parser("methodology", help="methodology lab (sectors, long-run, anomalies)")
    p_meth.add_argument("what", choices=["run"])

    p_pub = sub.add_parser("publish", help="rebuild the read models the website serves")
    p_pub.add_argument("what", choices=["run", "report"])

    p_res = sub.add_parser("research", help="story discovery and research packets")
    p_res.add_argument("what", choices=["scan", "packet", "script", "verify"])
    p_res.add_argument("--story", help="story slug (required for packet)")
    p_res.add_argument("--top", type=int, default=12, help="rows to print after a scan")

    from ge500.flip import cli as flip_cli
    flip_cli.add_parser(sub)

    sub.add_parser("health", help="collector health / integrity report")

    p_src = sub.add_parser("source", help="source panels and the 2026-09-30 data source switch")
    p_src.add_argument("what", choices=["panels", "report", "refine"])
    p_src.add_argument("--endpoints", default="1h,24h,5m",
                       help="refine: comma-separated subset of 5m,1h,24h")
    p_src.add_argument("--limit", type=int, help="refine: max intervals per endpoint this run")
    p_src.add_argument("--sleep", type=float, default=1.0, help="refine: seconds between requests")

    args = parser.parse_args(argv)
    config = load_config()
    setup_logging(config.home)

    try:
        if args.command == "db":
            from ge500.db.migrate import apply_migrations

            with db.connect(config.require_database()) as conn:
                applied = apply_migrations(conn)
            print(f"migrations applied: {applied or 'none (up to date)'}")
            return 0

        if args.command == "ingest":
            from ge500.ingest.interval import ingest_interval
            from ge500.ingest.latest import ingest_latest
            from ge500.ingest.mapping import ingest_mapping
            from ge500.ingest.timestamps import prev_completed_day, prev_completed_hour

            if args.interval and args.what in ("mapping", "latest"):
                raise SystemExit(f"ingest {args.what} has no --interval: the source only serves the present")
            client = WikiClient(config)
            with db.connect(config.require_database()) as conn:
                if args.what == "mapping":
                    run = ingest_mapping(conn, client)
                elif args.what == "latest":
                    run = ingest_latest(conn, client)
                elif args.what == "fivemin":
                    from ge500.ingest.timestamps import prev_completed_5m

                    interval = _parse_interval(args.interval, "5-minute") or prev_completed_5m()
                    run = ingest_interval(conn, client, "/5m", interval)
                elif args.what == "hourly":
                    interval = _parse_interval(args.interval, "hourly") or prev_completed_hour()
                    run = ingest_interval(conn, client, "/1h", interval)
                else:
                    interval = _parse_interval(args.interval, "daily") or prev_completed_day()
                    run = ingest_interval(conn, client, "/24h", interval)
            print(f"{run.job_name}: received={run.rows_received} "
                  f"inserted={run.rows_inserted} skipped={run.rows_skipped}")
            return 0

        if args.command == "run":
            return 1 if jobs.collect(config, args.wait) else 0

        if args.command == "source":
            if args.what == "panels":
                from ge500.source_panels import panel_rows

                for code, label, start, end, desc in panel_rows():
                    span = ((f"{start:%Y-%m-%d %H:%M}Z" if start else "...") + " -> "
                            + (f"{end:%Y-%m-%d %H:%M}Z" if end else "now"))
                    print(f"{code:<11} {span:<38} {label}")
                    print(f"{'':<11} {desc}")
                return 0
            with db.connect(config.require_database()) as conn:
                if args.what == "report":
                    from ge500.analytics import source_switch

                    print(source_switch.format_summary(source_switch.run(conn)))
                    return 0
                from ge500.backfill.refine import refine

                endpoints = ["/" + e.strip().lstrip("/") for e in args.endpoints.split(",")]
                totals = refine(conn, WikiClient(config), endpoints,
                                sleep_seconds=args.sleep, limit=args.limit)
            print(f"refine: intervals={totals.intervals} updated={totals.rows_updated} "
                  f"identical={totals.rows_identical} mismatched={totals.rows_mismatched} "
                  f"missing_at_source={totals.rows_missing_at_source} errors={totals.errors}")
            return 1 if totals.errors else 0

        if args.command == "backfill":
            item_ids = [int(x) for x in args.ids.split(",")] if args.ids else None
            with db.connect(config.require_database()) as conn:
                if args.what == "timeseries":
                    from ge500.backfill.timeseries import backfill_timeseries

                    run = backfill_timeseries(
                        conn, WikiClient(config), timestep=args.timestep, item_ids=item_ids,
                        limit=args.limit, sleep_seconds=args.sleep,
                        include_covered=args.include_covered)
                elif args.what == "weirdgloop":
                    from ge500.backfill.weirdgloop import backfill_weirdgloop

                    run = backfill_weirdgloop(conn, config, item_ids=item_ids,
                                              limit=args.limit, sleep_seconds=args.sleep,
                                              include_covered=args.include_covered)
                else:
                    from ge500.backfill.fivemin import backfill_fivemin

                    run = backfill_fivemin(conn, WikiClient(config), hours=args.hours,
                                           sleep_seconds=args.sleep)
            print(f"{run.job_name}: received={run.rows_received} "
                  f"inserted={run.rows_inserted} skipped={run.rows_skipped} "
                  f"failed={run.failed_requests} of {run.requests} requests")
            return 1 if run.failed_requests else 0

        if args.command == "analytics":
            with db.connect(config.require_database()) as conn:
                if args.what == "derive":
                    from ge500.analytics.derive_daily import derive

                    written, start, end = derive(conn)
                    print(f"derived {written} rows covering {start}..{end}")
                else:
                    from ge500.analytics.lab import run_characterize

                    run_characterize(conn)
            return 0

        if args.command == "flip":
            from ge500.flip import cli as flip_cli

            with db.connect(config.require_database()) as conn:
                return flip_cli.dispatch(conn, args)

        if args.command == "index":
            from ge500.analytics.lab import run_compare

            with db.connect(config.require_database()) as conn:
                run_compare(conn)
            return 0

        if args.command == "sectors":
            from ge500.sectors.classify import load_sectors

            with db.connect(config.require_database()) as conn:
                if args.what == "classify":
                    n, n_ex = _classify(conn)
                    print(f"classified {n} items; {n_ex} structural exclusions")
                else:
                    s = load_sectors(conn)
                    print(s.groupby("sector").size().sort_values(ascending=False).to_string())
                    print(f"\nreviewed: {(s.review_status != 'unreviewed').sum()}, "
                          f"fallback: {(s.classification_method == 'fallback').sum()}")
            return 0

        if args.command == "publish":
            with db.connect(config.require_database()) as conn:
                if args.what == "run":
                    from ge500.publish.run import publish_all, published_until

                    # New items first: a new armour set must be excluded before it can enter next to its own pieces.
                    _classify(conn)
                    totals = publish_all(conn)
                    print("published: " + ", ".join(f"{k}={v}" for k, v in totals.items()))
                    until, wanted = published_until(conn), prev_completed_day().date()
                    if until is None or until < wanted:
                        print(f"the newest published day is {until}, not {wanted}: its data has not been collected. "
                              "Run `run collect`, `analytics derive` and `publish run` again.", file=sys.stderr)
                        return 1
                else:
                    from ge500.publish.report import generate

                    headline = generate(conn)
                    conn.commit()
                    print(headline or "no report generated")
            return 0

        if args.command == "research":
            from ge500.research.run import packet as build_packet
            from ge500.research.run import scan as scan_stories

            with db.connect(config.require_database()) as conn:
                if args.what == "scan":
                    stories = scan_stories(conn)
                    print(f"\n{len(stories)} story candidates "
                          f"(output/research/story_candidates.md)\n")
                    for i, s in enumerate(stories[: args.top], start=1):
                        print(f"{i:2d}. [{s.score.total:5.1f}] {s.title_concept}")
                        print(f"     slug={s.slug}  category={s.category}  "
                              f"confidence={s.confidence}")
                elif args.what == "packet":
                    if not args.story:
                        print("--story is required for `research packet`", file=sys.stderr)
                        return 2
                    out = build_packet(conn, args.story)
                    print(f"packet written to {out}")
                elif args.what == "verify":
                    from ge500.research import data as rdata
                    from ge500.research import due_diligence as DD

                    for c in DD.run_all(rdata.load(conn), conn):
                        print(f"[{c.verdict:9s}] {c.name}: {c.finding}")
                else:
                    if not args.story:
                        print("--story is required for `research script`", file=sys.stderr)
                        return 2
                    from ge500.research.production import ClaimsNotMet
                    from ge500.research.run import script as build_script

                    try:
                        out = build_script(conn, args.story)
                    except ClaimsNotMet as exc:
                        print(exc, file=sys.stderr)
                        return 1
                    print(f"production files written to {out}")
            return 0

        if args.command == "methodology":
            from ge500.analytics.methodology_lab import run as run_methodology

            with db.connect(config.require_database()) as conn:
                run_methodology(conn)
            return 0

        if args.command == "health":
            from ge500.health.checks import format_report, run_checks

            with db.connect(config.require_database()) as conn:
                report, healthy = format_report(run_checks(conn))
            print(report)
            return 0 if healthy else 1

    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        log.warning("interrupted; in-flight transaction rolled back by connection close")
        return 130
    except RuntimeError as exc:
        log.error("%s", exc)
        return 1
    except Exception:
        log.exception("unhandled failure")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
