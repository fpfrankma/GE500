"""`python -m ge500 publish run` — rebuild every read model the website reads."""

from __future__ import annotations

import logging

import psycopg

from ge500.analytics.breadth import compute_breadth
from ge500.analytics.sector_index import sector_breadth
from ge500.ingest.runs import IngestRun
from ge500.publish import report as report_mod
from ge500.publish import store
from ge500.publish.series import Datasets, build_backcast, build_headline, build_sectors

log = logging.getLogger(__name__)


def publish_all(conn: psycopg.Connection) -> dict:
    with IngestRun(conn, "publish_all", endpoint=None) as run:
        ds = Datasets(conn)
        indices = build_headline(ds)
        ge500 = next(i for i in indices if i.code == "GE500")
        indices += build_sectors(ds)
        backcast = build_backcast(ds)
        if backcast is not None:
            indices.append(backcast)

        totals = {"indices": 0, "values": 0, "constituents": 0, "contributions": 0}
        for idx in indices:
            index_id = store.upsert_index(conn, idx)
            totals["indices"] += 1
            totals["values"] += store.write_values(conn, ds, idx, index_id)
            totals["constituents"] += store.write_constituents(conn, idx, index_id)
            if idx.kind == "headline":
                totals["contributions"] += store.write_contributions(conn, ds, idx, index_id)

        gone = store.drop_other_indices(conn, [idx.code for idx in indices])
        if gone:
            log.warning("no longer published, removed from the site: %s", ", ".join(gone))

        eligible = set(ge500.recent.weights.columns) if ge500.recent is not None else set()
        # Counted over the basket of each day, not over everything that was ever in one.
        members = ge500.recent.weights if ge500.recent is not None else None
        market_breadth = compute_breadth(ds.stats, eligible, members=members)
        sec_breadth = sector_breadth(ds.stats, ds.sectors, eligible, members=members)
        totals["breadth"] = store.write_breadth(conn, market_breadth, sec_breadth)
        totals["items"] = store.write_item_snapshot(conn, ds, ge500)
        totals["macro"] = store.write_macro(conn, ds)
        totals["panels"] = store.write_source_panels(conn)

        run.rows_received = totals["values"]
        run.rows_inserted = sum(v for k, v in totals.items() if k != "indices")

    # A run of its own: the tables above are already public, and a report that fails should show as a failure
    with IngestRun(conn, "publish_reports") as run:
        run.rows_inserted = report_mod.generate_all(conn)
    log.info("published: %s", totals)
    return totals


def published_until(conn: psycopg.Connection):
    """The newest date GE500 has a level for."""
    with conn.cursor() as cur:
        cur.execute("""SELECT max(v.date) FROM index_values v JOIN indices i USING (index_id)
                       WHERE i.code = 'GE500'""")
        return cur.fetchone()[0]
