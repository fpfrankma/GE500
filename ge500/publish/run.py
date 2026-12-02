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

        eligible = set(ge500.recent.weights.columns) if ge500.recent is not None else set()
        market_breadth = compute_breadth(ds.stats, eligible)
        sec_breadth = sector_breadth(ds.stats, ds.sectors, eligible)
        totals["breadth"] = store.write_breadth(conn, market_breadth, sec_breadth)
        totals["items"] = store.write_item_snapshot(conn, ds, ge500)
        totals["macro"] = store.write_macro(conn, ds)
        totals["panels"] = store.write_source_panels(conn)

        run.rows_received = totals["values"]
        run.rows_inserted = sum(v for k, v in totals.items() if k != "indices")

    report_mod.generate(conn)
    conn.commit()
    log.info("published: %s", totals)
    return totals
