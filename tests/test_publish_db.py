"""Publication read models against a real schema: provenance of the macro series."""

from __future__ import annotations

import pandas as pd
import pytest

from ge500.publish.series import Datasets
from ge500.publish.run import published_until
from ge500.publish.store import drop_other_indices, write_macro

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


def test_a_day_without_data_is_missing_not_zero(db_conn):
    """Nothing collected on 5 September. That day must not pull the week's average down."""
    class Gap(FakeDatasets):
        wiki_tv = FakeDatasets.wiki_tv.copy()
    Gap.wiki_tv.loc["2026-09-05"] = float("nan")
    write_macro(db_conn, Gap())
    with db_conn.cursor() as cur:
        cur.execute("SELECT DISTINCT value FROM macro_series WHERE code = 'ACTIVITY_GP_7D'")
        assert cur.fetchall() == [(1.0e9,)]


def test_an_index_that_is_no_longer_built_leaves_the_site(db_conn):
    with db_conn.cursor() as cur:
        for code in ("GE500", "SEC_OLD"):
            cur.execute("""INSERT INTO indices (code, name, kind, methodology_version, config_json)
                           VALUES (%s, %s, %s, 'test', '{}')
                           RETURNING index_id""", (code, code, "sector" if code == "SEC_OLD" else "headline"))
            index_id = cur.fetchone()[0]
            cur.execute("""INSERT INTO index_values (index_id, date, value, provenance, source)
                           VALUES (%s, '2026-09-08', 100, 'OBSERVED', 'x')""", (index_id,))
    assert drop_other_indices(db_conn, ["GE500", "GE500EW"]) == ["SEC_OLD"]
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM index_values")
        assert cur.fetchone() == (1,)
    assert str(published_until(db_conn)) == "2026-09-08"


def test_days_without_rows_are_found(db_conn, monkeypatch):
    """Ten days, the fifth without a single row: only that one is 'carried forward'."""
    from ge500.publish import series as S
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (1, 'x')")
        for day in [d for d in range(1, 11) if d != 5]:
            cur.execute("""INSERT INTO price_observations_daily (item_id, interval_start, avg_high_price,
                               avg_low_price, high_price_volume, low_price_volume, provenance)
                           VALUES (1, %s, 100, 99, 10, 10, 'observed')""", (f"2026-09-{day:02d}T00:00:00Z",))
    db_conn.commit()
    start, empty = S.collected_days(db_conn)
    assert start == pd.Timestamp("2026-09-01") and empty == {pd.Timestamp("2026-09-05")}
