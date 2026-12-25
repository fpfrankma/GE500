"""Publication read models against a real schema: provenance of the macro series."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from ge500.analytics.index_engine import IndexConfig, simulate

from ge500.publish.series import Datasets
from ge500.publish.run import published_until
from ge500.publish.store import drop_other_indices, write_contributions, write_macro, write_values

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


def _publish_days(conn, days: int = 12) -> None:
    """GE500 with two items over some days. The newest day's figures are different from every other day's."""
    dates = [d.date() for d in pd.date_range("2026-11-01", periods=days, freq="D")]
    with conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (1, 'Coal'), (2, 'Iron ore'), (3, 'Left out')")
        cur.execute("""INSERT INTO indices (code, name, kind, methodology_version, config_json)
                       VALUES ('GE500', 'GE500', 'headline', 'test', '{}') RETURNING index_id""")
        index_id = cur.fetchone()[0]
        for k, d in enumerate(dates):
            cur.execute("""INSERT INTO index_values (index_id, date, value, ret_1d, constituents, effective_n,
                                                     top10_weight, provenance, source)
                           VALUES (%s, %s, %s, 0.01, 2, 2, 1, 'OBSERVED', 'x')""", (index_id, d, 1000.0 + k))
            for item, ret in ((1, k / 100), (2, -k / 100), (3, 9.0)):
                cur.execute("""INSERT INTO daily_price_stats (item_id, date, representative_price, traded_value,
                                                              return_1d, source_quality, source_provenance)
                               VALUES (%s, %s, 100, 1000, %s, 'two_sided', 'observed')""", (item, d, ret))
                if item < 3:
                    cur.execute("INSERT INTO index_contributions VALUES (%s, %s, %s, 0.5, %s)",
                                (index_id, d, item, ret / 2))
        cur.execute("""INSERT INTO index_constituents (index_id, effective_date, item_id, weight, rank)
                       VALUES (%s, '2026-10-01', 1, 0.5, 1), (%s, '2026-10-01', 2, 0.5, 2)""", (index_id, index_id))
        cur.execute("""INSERT INTO item_daily_snapshot (item_id, date, name, slug, ret_1d, traded_value, in_ge500)
                       SELECT item_id, '2026-11-12', name, lower(name), 5.0, 1, true FROM items""")


def test_reports_are_written_for_missed_and_changed_days(db_conn):
    from ge500.publish import report
    _publish_days(db_conn)
    assert report.generate_all(db_conn) == 12
    with db_conn.cursor() as cur:
        cur.execute("SELECT date::text FROM market_reports")
        assert cur.fetchall() == [("2026-11-12",)]          # the first report ever starts the archive
        cur.execute("UPDATE market_reports SET date = '2026-11-01'")
    report.generate_all(db_conn)
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM market_reports")
        assert cur.fetchone() == (12,)
        cur.execute("UPDATE index_values SET value = 1500 WHERE date = '2026-11-02'")
    assert "2026-11-02" in [str(d) for d in report.outdated(db_conn)]
    assert "2026-11-03" not in [str(d) for d in report.outdated(db_conn)]
    report.generate_all(db_conn)
    with db_conn.cursor() as cur:
        cur.execute("SELECT facts_json->'ge500'->>'value' FROM market_reports WHERE date = '2026-11-02'")
        assert cur.fetchone() == ("1500.0",)


def test_an_older_report_uses_the_figures_of_its_own_day(db_conn):
    from datetime import date

    from ge500.publish.report import gather_facts
    _publish_days(db_conn)
    facts = gather_facts(db_conn, date(2026, 11, 4))
    assert [(g["name"], g["ret_1d"]) for g in facts["gainers"]] == [("Coal", 0.03), ("Iron ore", -0.03)]
    assert facts["top_contributors"][0]["ret_1d"] == 0.03
    assert {a["traded_value"] for a in facts["most_active"]} == {1000.0}


def test_a_week_with_a_rebuilt_day_in_it_is_not_observed(db_conn):
    class Backfilled(FakeDatasets):
        non_observed_dates = {pd.Timestamp("2026-09-02")}
    write_macro(db_conn, Backfilled())
    with db_conn.cursor() as cur:
        cur.execute("SELECT date::text, provenance FROM macro_series WHERE code = 'ACTIVITY_GP_7D' ORDER BY date")
        tiers = dict(cur.fetchall())
    assert tiers["2026-09-08"] == "RECONSTRUCTED" and tiers["2026-09-09"] == "OBSERVED"


def _index(conn) -> int:
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO items (item_id, name) VALUES (%s, %s)", [(i, f"item {i}") for i in range(1, 9)])
        cur.execute("""INSERT INTO indices (code, name, kind, methodology_version, config_json)
                       VALUES ('GE500', 'GE500', 'headline', 'test', '{}') RETURNING index_id""")
        return cur.fetchone()[0]


def test_weight_times_return_is_the_contribution(db_conn):
    days = pd.date_range("2025-01-01", periods=300, freq="D")
    rng = np.random.default_rng(4)
    price = pd.DataFrame(1000 * np.exp(rng.normal(0, 0.02, (300, 8)).cumsum(axis=0)), index=days, columns=range(1, 9))
    value = pd.DataFrame(1e9, index=days, columns=price.columns) * np.arange(1, 9)
    run = simulate(IndexConfig(name="t", universe_size=5, cap=0.5), price, value, start=days[70])
    index_id = _index(db_conn)
    assert write_contributions(db_conn, None, SimpleNamespace(recent=run), index_id) > 0
    with db_conn.cursor() as cur:
        cur.execute("SELECT date, item_id, weight::float8, contribution::float8 FROM index_contributions")
        rows = pd.DataFrame(cur.fetchall(), columns=["date", "item", "weight", "contribution"])
    returns = price.pct_change()
    expected = [returns.at[pd.Timestamp(r.date), r.item] * r.weight for r in rows.itertuples()]
    assert np.allclose(rows["contribution"], expected, atol=1e-9)
    assert np.allclose(rows.groupby("date")["weight"].sum(), 1.0)


@pytest.mark.parametrize("at,older", [(2, 3), (0, 0)])      # 0: there is no older history
def test_the_junction_day_belongs_to_the_older_history(db_conn, at, older):
    days = pd.date_range("2025-11-24", periods=5, freq="D")
    index_id = _index(db_conn)
    idx = SimpleNamespace(values=pd.Series(100.0, index=days), metrics=None, junction=days[at], code="GE500", forced_tier=None)
    ds = SimpleNamespace(observed_start=pd.Timestamp("2026-09-01"))
    ds.provenance_of = lambda date, junction: Datasets.provenance_of(ds, date, junction)
    write_values(db_conn, ds, idx, index_id)
    with db_conn.cursor() as cur:
        cur.execute("SELECT source FROM index_values ORDER BY date")
        assert [r[0] for r in cur.fetchall()] == ["weirdgloop"] * older + ["wiki_timeseries"] * (5 - older)
