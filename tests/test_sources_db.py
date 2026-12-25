"""Source separation, provenance tiers and sector-index invariants."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ge500.analytics import longrun
from ge500.analytics.index_engine import IndexConfig, recommended_config, simulate
from ge500.analytics.sector_index import MIN_CAP_HEADROOM, sector_configs
from ge500.analytics.sources import (
    MIN_VOLUME_COVERAGE, TIER_BACKCAST, TIER_OBSERVED, TIER_RECONSTRUCTED,
)

pytestmark_db = pytest.mark.db


# ---- provenance tiers ------------------------------------------------------------

def test_provenance_tiers_are_assigned_by_period():
    tv_start = pd.Timestamp("2019-01-01")
    observed = pd.Timestamp("2026-09-01")
    assert longrun.provenance_for(pd.Timestamp("2016-05-01"), tv_start, observed) == TIER_BACKCAST
    assert longrun.provenance_for(pd.Timestamp("2022-05-01"), tv_start, observed) == TIER_RECONSTRUCTED
    assert longrun.provenance_for(pd.Timestamp("2026-09-05"), tv_start, observed) == TIER_OBSERVED


def test_backcast_boundary_is_inclusive_of_the_tv_start_date():
    tv_start = pd.Timestamp("2019-01-01")
    assert longrun.provenance_for(tv_start, tv_start, None) == TIER_RECONSTRUCTED
    assert longrun.provenance_for(tv_start - pd.Timedelta(days=1), tv_start, None) == TIER_BACKCAST


def test_no_observed_tier_before_the_collector_started():
    tv_start = pd.Timestamp("2019-01-01")
    observed = pd.Timestamp("2026-09-01")
    for d in pd.date_range("2015-01-01", "2026-08-31", freq="180D"):
        assert longrun.provenance_for(d, tv_start, observed) != TIER_OBSERVED


def test_volume_coverage_bar_is_explicit():
    assert 0.5 < MIN_VOLUME_COVERAGE <= 1.0


# ---- source separation (schema-level) --------------------------------------------

@pytest.mark.db
def test_wiki_and_weirdgloop_live_in_separate_tables(db_conn):
    """A Weirdgloop write must be incapable of touching an observed wiki row."""
    from ge500.db.migrate import apply_migrations

    apply_migrations(db_conn)
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (1, 'Test item')")
        cur.execute(
            """INSERT INTO price_observations_daily
               (item_id, interval_start, avg_high_price, avg_low_price,
                high_price_volume, low_price_volume, provenance)
               VALUES (1, '2026-01-01 00:00+00', 100, 98, 10, 10, 'observed')""")
        cur.execute(
            """INSERT INTO daily_prices_weirdgloop (item_id, date, price, volume)
               VALUES (1, '2026-01-01', 555, 42)""")
        db_conn.commit()
        cur.execute("""SELECT avg_high_price, provenance FROM price_observations_daily
                       WHERE item_id = 1""")
        price, provenance = cur.fetchone()
        assert price == 100 and provenance == "observed"
        cur.execute("SELECT price FROM daily_prices_weirdgloop WHERE item_id = 1")
        assert cur.fetchone()[0] == 555


@pytest.mark.db
def test_derived_rows_cannot_claim_to_be_observations(db_conn):
    from ge500.db.migrate import apply_migrations

    apply_migrations(db_conn)
    import psycopg

    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO items (item_id, name) VALUES (1, 'Test item')")
        db_conn.commit()
        with pytest.raises(psycopg.errors.CheckViolation):
            cur.execute(
                """INSERT INTO daily_price_stats
                   (item_id, date, source_quality, source_provenance, provenance)
                   VALUES (1, '2026-01-01', 'two_sided', 'observed', 'observed')""")
        db_conn.rollback()


@pytest.mark.db
def test_every_eligible_item_has_exactly_one_sector(db_conn):
    from ge500.db.migrate import apply_migrations
    from ge500.sectors.classify import classify_all, store

    apply_migrations(db_conn)
    with db_conn.cursor() as cur:
        cur.executemany("INSERT INTO items (item_id, name) VALUES (%s, %s)",
                        [(1, "Abyssal whip"), (2, "Shark"), (3, "Zzz unknown")])
    db_conn.commit()
    items = pd.read_sql("SELECT item_id, name FROM items", db_conn)
    store(db_conn, classify_all(items))
    db_conn.commit()
    with db_conn.cursor() as cur:
        cur.execute("""SELECT item_id, count(*) FROM item_classifications
                       GROUP BY item_id HAVING count(*) > 1""")
        assert cur.fetchall() == []
        cur.execute("SELECT count(*) FROM item_classifications")
        assert cur.fetchone()[0] == 3


# ---- sector index construction ---------------------------------------------------

def test_small_sectors_get_a_feasible_cap():
    base = recommended_config()
    cfgs = sector_configs(base, pd.DataFrame(), {"Tiny": 19, "Large": 200})
    assert cfgs["Tiny"].cap_for(19) == pytest.approx(MIN_CAP_HEADROOM / 19)
    assert cfgs["Tiny"].cap_for(12) * 12 > 1.0          # also when an earlier basket was smaller
    assert cfgs["Large"].cap_for(200) == base.cap       # global cap already feasible
    assert base.cap_for(20) == base.cap                 # GE500's own cap never moves


def test_sectors_below_the_minimum_are_not_published():
    base = recommended_config()
    cfgs = sector_configs(base, pd.DataFrame(), {"Sparse": 3, "Ok": 50})
    assert "Sparse" not in cfgs
    assert "Ok" in cfgs


def test_sector_index_weights_sum_to_one_and_respect_its_own_cap():
    rng = np.random.default_rng(11)
    idx = pd.date_range("2025-01-01", periods=300, freq="D")
    items = list(range(1, 21))
    price = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.01, (300, 20)), axis=0)),
                         index=idx, columns=items)
    tv = pd.DataFrame(rng.lognormal(16, 0.3, (300, 20)), index=idx, columns=items)
    base = recommended_config()
    cfg = sector_configs(base, pd.DataFrame(), {"S": 20})["S"]
    cfg = IndexConfig(**{**cfg.__dict__, "min_median_tv": 1.0, "min_history_days": 30,
                         "max_daily_vol": None})
    res = simulate(cfg, price, tv, unit_volume=tv)
    for _d, w in res.target_weights.items():
        assert w.sum() == pytest.approx(1.0)
        assert (w <= cfg.cap_for(len(w)) + 1e-9).all()
        assert w.max() > 1.05 * w.min()                 # and it didn't fall back to equal weight


def test_a_smaller_earlier_basket_keeps_its_weights():
    """Ten members at first and twenty later. With one cap for both, made for twenty, the ten went to equal weight."""
    idx = pd.date_range("2025-01-01", periods=400, freq="D")
    items = list(range(1, 21))
    price = pd.DataFrame({i: 100.0 + np.arange(400) * 0.01 for i in items}, index=idx)
    price.loc[:idx[180], items[10:]] = np.nan
    tv = pd.DataFrame({i: 1e6 * i for i in items}, index=idx).astype(float).where(price.notna())
    cfg = IndexConfig(name="s", universe_size=None, cap=0.02, cap_headroom=MIN_CAP_HEADROOM, min_median_tv=1.0,
                      min_history_days=30, max_daily_vol=None, valuation_policy="F_circuit_breaker")
    res = simulate(cfg, price, tv, unit_volume=tv)
    sizes = {len(w): res.caps[d] for d, w in res.target_weights.items()}
    assert sizes == {10: pytest.approx(0.15), 20: pytest.approx(0.075)}
    first = next(iter(res.target_weights.values()))
    assert first.max() == pytest.approx(0.15) and first.max() > 2 * first.min()


def test_sector_index_is_continuous_across_a_constituent_change():
    idx = pd.date_range("2025-01-01", periods=250, freq="D")
    items = list(range(1, 13))
    price = pd.DataFrame(100.0, index=idx, columns=items)   # flat market
    tv = pd.DataFrame(1e6, index=idx, columns=items)
    tv.loc[idx[120]:, 12] = 1.0        # item 12 collapses out of the sector
    tv.loc[idx[120]:, 11] = 1e9        # item 11 becomes dominant
    cfg = IndexConfig(name="sector", universe_size=None, weighting="capped_tv",
                      cap=0.2, rebalance="M", buffer=0.0, min_history_days=30,
                      min_trading_frac=0.5, min_median_tv=1.0, max_daily_vol=None)
    res = simulate(cfg, price, tv, unit_volume=tv)
    assert res.values.min() == pytest.approx(1000.0)
    assert res.values.max() == pytest.approx(1000.0)


# ---- methodology reproducibility -------------------------------------------------

def test_recommended_config_is_stable_and_declares_its_policy():
    a, b = recommended_config(), recommended_config()
    assert a == b
    assert a.valuation_policy in {"A_raw", "B_winsorize", "C_freeze", "D_reference",
                                  "E_confirmed", "F_circuit_breaker"}
    assert a.cap is not None and a.universe_size is not None


def test_methodology_document_renders_from_measured_values():
    from ge500.analytics.methodology_doc import render

    text = render({"tv_start": pd.Timestamp("2019-01-01"),
                   "volume_coverage": pd.DataFrame({"year": [2019], "volume_coverage": [0.98]}),
                   "source_overall": pd.DataFrame({"metric": ["median"], "value": [0.01]})})
    assert "GE500 Index Methodology" in text
    assert "2019-01-01" in text
    assert "not affiliated with" in text.lower()
    # the document must state the survivorship limitation, not bury it
    assert "urvivorship" in text
