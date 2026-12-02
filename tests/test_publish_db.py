"""Publication read models against a real schema: provenance of the macro series."""

from __future__ import annotations

import pandas as pd
import pytest

from ge500.publish.series import Datasets
from ge500.publish.store import write_macro

pytestmark = pytest.mark.db


class FakeDatasets:
    """The slice of Datasets that write_macro reads."""

    observed_start = pd.Timestamp("2026-09-01")
    non_observed_dates: set = set()
    wiki_start = pd.Timestamp("2025-11-26")
    wiki_tv = pd.DataFrame({1: [1.0e9] * 10},
                           index=pd.date_range("2026-09-01", periods=10, freq="D"))

    def provenance_of(self, date, junction):
        return Datasets.provenance_of(self, date, junction)


def test_weirdgloop_bond_prices_are_never_labelled_observed(db_conn):
    """The Bond series comes from Weirdgloop, a backfilled second source. A row
    dated after the collector started is still not something it observed."""
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (900, 'Old school bond')")
        cur.executemany(
            "INSERT INTO daily_prices_weirdgloop (item_id, date, price) VALUES (900, %s, %s)",
            [("2026-08-30", 11_000_000), ("2026-09-05", 11_200_000)])
    write_macro(db_conn, FakeDatasets())
    with db_conn.cursor() as cur:
        cur.execute("""SELECT date::text, provenance, source FROM macro_series
                       WHERE code = 'BOND_GP' ORDER BY date""")
        rows = cur.fetchall()
        cur.execute("""SELECT DISTINCT provenance FROM macro_series
                       WHERE code = 'ACTIVITY_GP_7D'""")
        activity_tiers = {r[0] for r in cur.fetchall()}
    assert rows == [("2026-08-30", "RECONSTRUCTED", "weirdgloop"),
                    ("2026-09-05", "RECONSTRUCTED", "weirdgloop")]
    # the collector's own volume totals after its start date are observed
    assert activity_tiers == {"OBSERVED"}
