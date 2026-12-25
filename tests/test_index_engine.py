"""Index engine invariants: lookahead, caps, continuity, determinism, churn."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from dataclasses import replace

from ge500.analytics.index_engine import (
    IndexConfig, apply_cap, rebalance_schedule, recommended_config, simulate, summarize,
)


def make_market(n_items=8, days=300, seed=7, start="2025-01-01"):
    """Synthetic market: random-walk prices, stable positive traded value."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days, freq="D")
    items = list(range(1, n_items + 1))
    prices = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (days, n_items)), axis=0)),
        index=idx, columns=items)
    # item k trades ~10^k gp/day so ranks are unambiguous
    tv = pd.DataFrame(
        np.tile([10.0 ** (4 + k / 2) for k in range(n_items)], (days, 1))
        * rng.lognormal(0, 0.1, (days, n_items)),
        index=idx, columns=items)
    return prices, tv


def cfg(**kw) -> IndexConfig:
    defaults = dict(name="test", universe_size=5, weighting="traded_value", cap=None,
                    rebalance="Q", buffer=0.0, min_history_days=30,
                    min_trading_frac=0.5, min_median_tv=1.0)
    defaults.update(kw)
    return IndexConfig(**defaults)


def test_no_lookahead_truncation_equivalence():
    """THE lookahead test: the index computed on data up to T must be identical
    to the full-sample index restricted to dates <= T."""
    prices, tv = make_market()
    cut = prices.index[220]
    full = simulate(cfg(), prices, tv)
    trunc = simulate(cfg(), prices.loc[:cut], tv.loc[:cut])
    overlap = trunc.values.index
    pd.testing.assert_series_equal(full.values.loc[overlap], trunc.values,
                                   check_exact=False, rtol=1e-12)


def test_no_lookahead_with_the_published_configuration():
    """The same truncation test on the configuration `publish run` uses:
    circuit-breaker valuation, weight cap, rank buffer, volatility screen and
    single-panel volume windows, on a calendar that spans the 2026-09-30 source
    switch. A constituent doubles on high volume on the cut date, so a policy
    that peeked at t+1 would value that day differently with and without the
    future (the E_confirmed control proves the test can see it)."""
    prices, tv = make_market(n_items=12, days=300, start="2026-05-01")
    units = tv / prices
    cut = prices.index[220]
    prices.loc[cut:, 12] *= 2.0          # item 12 is a constituent (largest traded value)
    units.loc[cut, 12] *= 10

    def gap(policy: str) -> float:
        config = replace(recommended_config("T"), universe_size=6, cap=0.25,
                         min_median_tv=1.0, min_history_days=30, valuation_policy=policy)
        full = simulate(config, prices, tv, unit_volume=units, volume_panels=True)
        trunc = simulate(config, prices.loc[:cut], tv.loc[:cut],
                         unit_volume=units.loc[:cut], volume_panels=True)
        assert set(full.volume_panel.values()) == {"runelite", "jagex"}
        return float((full.values.loc[trunc.values.index] - trunc.values).abs().max())

    assert recommended_config().valuation_policy == "F_circuit_breaker"
    assert gap("F_circuit_breaker") < 1e-9
    assert gap("E_confirmed") > 1.0     # declared t+1 policy: the test detects it


def test_future_volume_cannot_change_past_selection():
    prices, tv = make_market()
    tampered = tv.copy()
    tampered.iloc[-30:, 0] *= 1e9  # item 1 becomes huge, but only in the future
    base = simulate(cfg(), prices, tv)
    tamp = simulate(cfg(), prices, tampered)
    last_pre = [d for d in base.rebalance_dates if d < tampered.index[-30]]
    for d in last_pre:
        assert set(base.target_weights[d].index) == set(tamp.target_weights[d].index)
        pd.testing.assert_series_equal(base.target_weights[d], tamp.target_weights[d])


def test_weights_sum_to_one_and_caps_respected():
    prices, tv = make_market()
    res = simulate(cfg(weighting="capped_tv", cap=0.25), prices, tv)
    for d, w in res.target_weights.items():
        assert w.sum() == pytest.approx(1.0)
        assert (w <= 0.25 + 1e-9).all()


def test_apply_cap_redistributes_and_handles_infeasible():
    w = pd.Series([0.9, 0.05, 0.05], index=[1, 2, 3])
    capped = apply_cap(w, 0.5)
    assert capped.sum() == pytest.approx(1.0)
    assert capped.max() <= 0.5 + 1e-9
    assert capped[2] == pytest.approx(capped[3])
    # cap * N < 1 is infeasible -> equal weight fallback
    infeasible = apply_cap(w, 0.2)
    assert infeasible.tolist() == pytest.approx([1 / 3] * 3)


def test_deterministic():
    prices, tv = make_market()
    a = simulate(cfg(), prices, tv)
    b = simulate(cfg(), prices, tv)
    pd.testing.assert_series_equal(a.values, b.values)


def test_divisor_continuity_no_jump_on_constituent_swap():
    """Flat prices + a forced constituent change => index must stay flat."""
    idx = pd.date_range("2025-01-01", periods=250, freq="D")
    items = [1, 2, 3, 4, 5, 6]
    prices = pd.DataFrame(100.0, index=idx, columns=items)  # perfectly flat
    tv = pd.DataFrame(1e6, index=idx, columns=items)
    # item 6 collapses in traded value mid-sample; item 5 rises: membership swaps
    tv.loc[idx[120]:, 6] = 1.0
    tv.loc[idx[120]:, 5] = 1e9
    res = simulate(cfg(universe_size=4, rebalance="M"), prices, tv)
    assert res.values.min() == pytest.approx(1000.0)
    assert res.values.max() == pytest.approx(1000.0)


def test_the_level_is_carried_across_rebalances():
    """Every price rises 1% a day, so the index does too, whatever is swapped and on every rebalance day.
    Resetting the level at a rebalance, or pricing the new basket on the day itself, breaks this."""
    idx = pd.date_range("2025-01-01", periods=250, freq="D")
    rise = 100.0 * 1.01 ** np.arange(250)
    prices = pd.DataFrame({k: rise * k for k in range(1, 7)}, index=idx)
    tv = pd.DataFrame(1e6, index=idx, columns=prices.columns)
    tv.loc[idx[120]:, 1] = 1.0
    tv.loc[idx[120]:, 5] = 1e9
    res = simulate(cfg(universe_size=5, rebalance="M"), prices, tv)
    assert len(res.rebalance_dates) > 4
    baskets = [frozenset(w.index) for w in res.target_weights.values()]
    assert len(set(baskets)) > 1, "nothing was swapped"
    assert res.values.pct_change().dropna().to_numpy() == pytest.approx(0.01)


def test_a_rebalance_knows_nothing_of_its_own_day():
    """Selection and weights on day T use data up to T-1. What trades on T itself must not matter."""
    prices, tv = make_market()
    base = simulate(cfg(), prices, tv)
    day = base.rebalance_dates[1]
    tampered = tv.copy()
    # A median over 90 days only moves if that day was on one side of it, so do it to every item, both ways.
    tampered.loc[day] = [0.0 if value > base_day else 1e12 for value, base_day in
                         zip(tv.loc[day], tv.loc[day - pd.Timedelta(days=89):day].median())]
    prices_t = prices.copy()
    prices_t.loc[day, 2] = np.nan
    got = simulate(cfg(), prices_t, tampered)
    pd.testing.assert_series_equal(base.target_weights[day], got.target_weights[day])


def _breaker(**kw) -> IndexConfig:
    return cfg(valuation_policy="F_circuit_breaker", winsorize_daily=0.5, max_daily_vol=None, **kw)


def test_contributions_add_up_to_the_index_return_every_day():
    """Also on a rebalance day, where the basket changes, and while the breaker holds a price back."""
    prices, tv = make_market()
    tv.iloc[120:, 0] = 1e12                                # the smallest item becomes the largest
    base = simulate(_breaker(rebalance="M"), prices, tv)
    prices.loc[prices.index[150]:, 8] *= 4.0               # takes the breaker several days
    res = simulate(_breaker(rebalance="M"), prices, tv)
    assert 8 in res.contributions and not base.values.equals(res.values)
    assert len({frozenset(w.index) for w in res.target_weights.values()}) > 1
    returns = res.values.pct_change().dropna()
    total = res.contributions.sum(axis=1).loc[returns.index]
    assert total.to_numpy() == pytest.approx(returns.to_numpy(), abs=1e-12)
    assert set(res.rebalance_dates[1:]) <= set(returns.index)


def test_an_item_in_the_middle_of_a_jump_waits_for_the_next_rebalance():
    """It triples two days before the rebalance and then stands still: nothing of that belongs to the index."""
    idx = pd.date_range("2025-01-01", periods=250, freq="D")
    prices = pd.DataFrame(100.0, index=idx, columns=range(1, 8))
    tv = pd.DataFrame(1e6, index=idx, columns=prices.columns)
    tv[7] = 1e9
    days = simulate(_breaker(), prices, tv).rebalance_dates
    prices.loc[days[0] - pd.Timedelta(days=2):, 7] = 300.0
    res = simulate(_breaker(), prices, tv)
    assert 7 not in res.target_weights[days[0]] and 7 in res.target_weights[days[1]]
    assert res.values.to_numpy() == pytest.approx(1000.0)
    # one that is already in stays in, and its jump counts in full
    prices.loc[:, 7] = 100.0
    prices.loc[days[1] - pd.Timedelta(days=2):, 7] = 300.0
    res = simulate(_breaker(), prices, tv)
    assert 7 in res.target_weights[days[1]] and res.values.iloc[-1] > 1100.0


def test_unreported_volume_is_not_a_day_without_trade():
    prices, tv = make_market(n_items=8)
    tv[8] = 1e9
    gaps = tv.copy()
    gaps.iloc[::4, 7] = np.nan               # a quarter of the days not reported
    gaps.iloc[::2, 6] = np.nan               # half of them: too little to judge by
    known = simulate(cfg(universe_size=None, min_trading_frac=0.7), prices, tv, volume_gaps_unknown=True)
    res = simulate(cfg(universe_size=None, min_trading_frac=0.7), prices, gaps, volume_gaps_unknown=True)
    first = known.rebalance_dates[0]
    assert 7 in known.target_weights[first] and 7 not in res.target_weights[first]
    varied = tv.copy()
    varied[8] = np.where(np.arange(len(tv)) % 4 == 1, 2e9, np.where(np.arange(len(tv)) % 4 == 2, 1e9, 3e9))
    varied.iloc[::4, 7] = np.nan
    config = cfg(universe_size=None, min_trading_frac=0.7, weighting="traded_value")
    right = simulate(config, prices, varied, volume_gaps_unknown=True).target_weights[first][8]
    as_zero = simulate(config, prices, varied).target_weights[first][8]
    assert right > as_zero                   # median of 1, 2, 3 is 2; with a zero in between it is 1.5


def test_normalized_to_base_value():
    prices, tv = make_market()
    res = simulate(cfg(), prices, tv)
    assert res.values.iloc[0] == pytest.approx(1000.0, rel=1e-9)


def test_missing_prices_freeze_not_zero():
    prices, tv = make_market()
    dead = prices.columns[-1]  # highest tv -> certainly selected
    start = prices.index[150]
    prices.loc[start:, dead] = np.nan  # stops trading forever
    res = simulate(cfg(), prices, tv)
    assert res.values.notna().all()
    # the dead item cannot single-handedly crater the index on its death day
    assert res.values.pct_change().abs().max() < 0.2
    assert res.stale_fraction.loc[start:].max() > 0


def test_disappearing_item_removed_at_next_rebalance():
    prices, tv = make_market()
    dead = prices.columns[-1]
    start = prices.index[150]
    prices.loc[start:, dead] = np.nan
    res = simulate(cfg(), prices, tv)
    later = [d for d in res.rebalance_dates if d > start + pd.Timedelta(days=10)]
    for d in later:
        assert dead not in res.target_weights[d].index


def test_newly_eligible_item_enters_only_after_history_requirement():
    prices, tv = make_market(days=400)
    newcomer = 99
    born = prices.index[200]
    prices[newcomer] = np.nan
    prices.loc[born:, newcomer] = 100.0
    tv[newcomer] = np.nan
    tv.loc[born:, newcomer] = 1e12  # instantly the biggest item by traded value
    res = simulate(cfg(min_history_days=60), prices, tv)
    for d in res.rebalance_dates:
        members = res.target_weights[d].index
        if d < born + pd.Timedelta(days=60):
            assert newcomer not in members, f"newcomer entered too early at {d}"
    assert any(newcomer in res.target_weights[d].index for d in res.rebalance_dates
               if d >= born + pd.Timedelta(days=61))


def test_rebalance_schedule_frequencies():
    idx = pd.date_range("2025-01-01", "2026-01-01", freq="D")
    start = pd.Timestamp("2025-02-01")
    assert len(rebalance_schedule(idx, "M", start)) == 12
    assert len(rebalance_schedule(idx, "Q", start)) == 4
    assert len(rebalance_schedule(idx, "S", start)) == 2


def test_buffer_reduces_turnover():
    rng = np.random.default_rng(3)
    idx = pd.date_range("2025-01-01", periods=400, freq="D")
    items = list(range(1, 41))
    prices = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (400, 40)), axis=0)),
        index=idx, columns=items)
    # noisy traded values around a common level -> rank churn at the boundary
    tv = pd.DataFrame(rng.lognormal(13, 0.4, (400, 40)), index=idx, columns=items)
    no_buf = simulate(cfg(universe_size=20, rebalance="M", buffer=0.0), prices, tv)
    buf = simulate(cfg(universe_size=20, rebalance="M", buffer=0.3), prices, tv)
    assert buf.turnover.mean() < no_buf.turnover.mean()


def test_equal_weight_is_equal():
    prices, tv = make_market()
    res = simulate(cfg(weighting="equal"), prices, tv)
    for d, w in res.target_weights.items():
        assert w.max() - w.min() < 1e-12


def test_vol_screen_excludes_pathological_printers():
    prices, tv = make_market()
    junk = prices.columns[-1]  # top traded value -> would surely be selected
    rng = np.random.default_rng(1)
    # dead-item behavior: price randomly prints 100x then collapses
    spikes = rng.choice([1.0, 100.0], size=len(prices), p=[0.9, 0.1])
    prices[junk] = 100.0 * spikes
    screened = simulate(cfg(max_daily_vol=0.15), prices, tv)
    unscreened = simulate(cfg(max_daily_vol=None, winsorize_daily=None), prices, tv)
    for d in screened.rebalance_dates:
        assert junk not in screened.target_weights[d].index
    assert any(junk in unscreened.target_weights[d].index for d in unscreened.rebalance_dates)


def test_winsorize_bounds_single_day_impact():
    prices, tv = make_market()
    item = prices.columns[-1]
    shock_day = prices.index[200]
    prices.loc[shock_day:, item] *= 50  # +4900% overnight, sustained
    res = simulate(cfg(max_daily_vol=None, winsorize_daily=0.5), prices, tv)
    w_before = res.weights.shift(1).loc[shock_day, item]
    day_move = res.values.pct_change().loc[shock_day]
    assert day_move <= w_before * 0.5 + 0.05  # at most weight * clip (+ market noise)


def test_summarize_produces_finite_metrics():
    prices, tv = make_market()
    res = simulate(cfg(), prices, tv)
    s = summarize(res)
    for key in ("final_value", "ann_volatility", "max_drawdown", "avg_effective_n"):
        assert np.isfinite(s[key])
