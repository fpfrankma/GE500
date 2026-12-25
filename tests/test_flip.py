"""Tests for the flipping research package.

The important ones are the no-lookahead tests. Everything this package claims
rests on the simulation being causal, and that is a property you can only trust
if it is mechanically checked: run the backtest on data truncated at bar T and
it must produce exactly what the full run produced up to bar T. If any decision
peeked at a future bar, the two diverge.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ge500.flip import backtest as BT
from ge500.flip import portfolio as PF
from ge500.flip import swing as SW
from ge500.flip.backtest import backtest_item
from ge500.flip.fills import (FillAssumptions, buy_fill_quantity,
                              sell_fill_quantity, two_sided_share)
from ge500.flip.tax import (NOT_RESELLABLE, breakeven_sell, effective_tax_rate, ge_tax,
                            net_margin)


# --------------------------------------------------------------------------- tax
def test_tax_is_two_percent_floored():
    assert ge_tax(1000) == 20
    assert ge_tax(149) == 2          # floor(2.98)
    assert ge_tax(150) == 3
    assert all(ge_tax(50 * k) == k for k in range(1, 5000))      # exact at every step


def test_no_tax_below_fifty():
    assert ge_tax(49) == 0
    assert ge_tax(50) == 1


def test_tax_follows_the_date_of_the_sale():
    assert ge_tax(1000, when="2021-12-08") == 0
    assert ge_tax(1000, when="2021-12-09") == 10
    assert ge_tax(99, when="2025-05-28") == 0
    assert ge_tax(1000, when="2025-05-28") == 10
    assert ge_tax(1000, when="2025-05-29") == 20
    days = pd.Series(pd.to_datetime(["2020-01-01", "2024-01-01", "2026-01-01"]))
    assert ge_tax(np.array([1000.0] * 3), when=days).tolist() == [0.0, 10.0, 20.0]


def test_tax_cap_binds_at_two_hundred_fifty_million():
    assert ge_tax(250_000_000) == 5_000_000
    assert ge_tax(2_000_000_000) == 5_000_000
    # below the cap it is still a true 2%
    assert ge_tax(249_000_000) == 4_980_000


def test_exempt_items_pay_nothing():
    assert ge_tax(1_000_000, exempt=True) == 0
    assert net_margin(100, 1_000_000, exempt=True) == 1_000_000 - 100


def test_effective_rate_falls_above_the_cap():
    assert effective_tax_rate(1_000_000) == pytest.approx(0.02, abs=1e-6)
    assert effective_tax_rate(2_000_000_000) == pytest.approx(0.0025, abs=1e-6)


def test_breakeven_sell_never_loses():
    for buy in (1, 49, 50, 99, 100, 137, 5_000, 1_234_567, 249_000_000, 900_000_000):
        sell = breakeven_sell(buy)
        assert net_margin(buy, sell) >= 0
        assert net_margin(buy, sell - 1) < 0, f"{sell} is not the lowest price for {buy}"


def test_tax_is_vectorised():
    out = ge_tax(np.array([50.0, 1000.0, 1e9]))
    assert out.tolist() == [1.0, 20.0, 5_000_000.0]


# ------------------------------------------------------------------------- fills
def test_buy_fills_only_when_someone_instant_sold_at_or_below_our_price():
    a = FillAssumptions(participation=0.5)
    assert buy_fill_quantity(100, 90, 40, a) == 20      # flow at 90 <= our 100
    assert buy_fill_quantity(100, 110, 40, a) == 0      # flow only above our bid
    assert buy_fill_quantity(100, 90, 0, a) == 0        # no flow at all


def test_sell_fills_only_when_someone_instant_bought_at_or_above_our_price():
    a = FillAssumptions(participation=0.5)
    assert sell_fill_quantity(100, 110, 40, a) == 20
    assert sell_fill_quantity(100, 90, 40, a) == 0


def test_participation_scales_quantity_linearly():
    for p in (0.05, 0.1, 0.25):
        a = FillAssumptions(participation=p)
        assert buy_fill_quantity(100, 90, 1000, a) == np.floor(1000 * p)


def test_two_sided_share():
    assert two_sided_share([1, 1, np.nan], [1, 1, 1], [5, 0, 5], [5, 5, 5]) == pytest.approx(1 / 3)


# ---------------------------------------------------------------------- fixtures
def _bars(hi, lo, hv=None, lv=None) -> pd.DataFrame:
    n = len(hi)
    return pd.DataFrame({
        "hi": np.asarray(hi, dtype="float64"),
        "lo": np.asarray(lo, dtype="float64"),
        "hv": np.full(n, 1000.0) if hv is None else np.asarray(hv, dtype="float64"),
        "lv": np.full(n, 1000.0) if lv is None else np.asarray(lv, dtype="float64"),
    })


# ------------------------------------------------------------------ no-lookahead
@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4])
def test_backtest_is_causal_under_truncation(seed):
    """A run on the first T bars must match the full run's first T bars.

    This is the property that makes the whole package meaningful. If a decision
    at bar t ever consulted bar t+1, extending the data would change the past.
    """
    rng = np.random.default_rng(seed)
    n = 300
    mid = 1000 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars = _bars(mid * 1.02, mid * 0.98,
                 hv=rng.integers(0, 5000, n), lv=rng.integers(0, 5000, n))
    a = FillAssumptions(participation=0.1)

    full = backtest_item(bars, 1, "x", 10_000, a)
    for T in (50, 120, 200, 299):
        part = backtest_item(bars.iloc[:T].reset_index(drop=True), 1, "x", 10_000, a)
        assert part.equity_curve == pytest.approx(full.equity_curve[:len(part.equity_curve)]), (
            f"truncating at bar {T} changed the simulated past")


def test_future_bars_cannot_change_earlier_decisions():
    """Rewriting only the tail must leave the head of the equity curve identical."""
    rng = np.random.default_rng(7)
    n = 200
    mid = 1000 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    bars = _bars(mid * 1.03, mid * 0.97,
                 hv=rng.integers(0, 3000, n), lv=rng.integers(0, 3000, n))
    a = FillAssumptions(participation=0.1)
    base = backtest_item(bars, 1, "x", 10_000, a)

    tampered = bars.copy()
    tampered.loc[150:, "hi"] *= 10      # a spectacular future that must not leak back
    tampered.loc[150:, "lo"] *= 10
    other = backtest_item(tampered, 1, "x", 10_000, a)

    # equity_curve[i] is the equity after bar i+1, and the equity after bar 150
    # legitimately reflects fills that occurred during bar 150 — that is the
    # outcome of an earlier decision, not knowledge of it. So the comparable
    # region ends with bar 149, at index 148.
    assert base.equity_curve[:149] == pytest.approx(other.equity_curve[:149])


def test_swing_signals_are_shifted():
    """Every signal column for day t must be computable without day t's own bar."""
    n = 120
    rng = np.random.default_rng(3)
    px = 1000 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    df = pd.DataFrame({
        "item_id": 1, "d": pd.date_range("2025-01-01", periods=n, freq="D"),
        "hi": px * 1.02, "lo": px * 0.98, "hv": 500.0, "lv": 500.0,
        "name": "x", "buy_limit": 1000.0,
    })
    p = SW.SwingParams(lookback=10)
    sig = SW.build_signals(df, p)

    tampered = df.copy()
    tampered.loc[60:, ["hi", "lo"]] *= 5
    sig2 = SW.build_signals(tampered, p)
    for col in ("z", "ma", "sd", "ret_lb", "liq", "typ_spread", "edge"):
        # Up to and including day 60, whose own bar is the first one changed.
        a, b = sig[col].to_numpy()[:61], sig2[col].to_numpy()[:61]
        both = np.isfinite(a) & np.isfinite(b)
        assert np.allclose(a[both], b[both]), f"{col} leaked information from the future"


# ------------------------------------------------------------------ engine rules
def test_never_opens_a_flip_the_tax_cannot_pay():
    """A one-gp spread on a 10,000 gp item loses 100 gp of tax every round trip."""
    bars = _bars(np.full(60, 10_001.0), np.full(60, 10_000.0))
    res = backtest_item(bars, 1, "x", 10_000, FillAssumptions(participation=0.5))
    assert res.units_bought == 0
    assert res.realised_gp == 0


def test_trades_when_the_spread_clears_the_tax():
    bars = _bars(np.full(60, 11_000.0), np.full(60, 10_000.0))
    res = backtest_item(bars, 1, "x", 10_000, FillAssumptions(participation=0.5))
    assert res.round_trips > 0
    assert res.realised_gp > 0


def test_buy_limit_is_never_exceeded_in_any_window():
    limit, window = 100.0, 48
    bars = _bars(np.full(300, 11_000.0), np.full(300, 10_000.0),
                 hv=np.full(300, 1e9), lv=np.full(300, 1e9))
    a = FillAssumptions(participation=1.0, limit_window_bars=window)
    res = backtest_item(bars, 1, "x", limit, a)
    windows = len(bars) / window
    assert res.units_bought <= limit * windows + limit   # at most one partial window over


def test_leftover_inventory_is_marked_not_ignored():
    """Price collapses and never recovers: the loss must appear, not hide."""
    hi = np.concatenate([np.full(30, 11_000.0), np.full(30, 1_000.0)])
    lo = np.concatenate([np.full(30, 10_000.0), np.full(30, 900.0)])
    res = backtest_item(_bars(hi, lo), 1, "x", 10_000,
                        FillAssumptions(participation=0.5, max_hold_bars=10_000))
    assert res.total_gp < res.realised_gp or res.unrealised_gp <= 0


def test_exit_flow_gate_blocks_items_you_could_not_sell():
    """Wide spread, but nobody ever instant-buys, so the sell leg can never fill."""
    n = 120
    bars = _bars(np.full(n, 11_000.0), np.full(n, 10_000.0),
                 hv=np.zeros(n), lv=np.full(n, 1000.0))
    res = backtest_item(bars, 1, "x", 10_000, FillAssumptions(participation=0.5))
    assert res.units_bought == 0, "bought an item with no exit liquidity"


def test_time_stop_closes_a_stuck_position():
    """Buy side trades forever, sell side dries up after the entry."""
    n = 200
    hv = np.full(n, 1000.0)
    hv[3:] = 0.0
    bars = _bars(np.full(n, 11_000.0), np.full(n, 10_000.0), hv=hv, lv=np.full(n, 1000.0))
    res = backtest_item(bars, 1, "x", 10_000,
                        FillAssumptions(participation=0.5, max_hold_bars=20))
    assert res.stopped_out >= 1
    assert res.end_units == 0


# -------------------------------------------------------------------- portfolio
def _pool(**over) -> pd.DataFrame:
    base = pd.DataFrame({
        "item_id": [1, 2, 3, 4],
        "name": list("abcd"),
        "gp_per_hour": [100.0, 90.0, 80.0, 10.0],
        "capital_required": [1000.0, 500.0, 500.0, 10.0],
        "round_trips": [20, 20, 20, 20],
        "win_rate": [0.9, 0.9, 0.9, 0.9],
    })
    return base.assign(**over)


def test_allocator_respects_the_slot_limit():
    a = PF.allocate(_pool(), capital=1e9, slots=2)
    assert len(a.items) == 2


def test_allocator_respects_the_budget():
    a = PF.allocate(_pool(), capital=1100, slots=4)
    assert a.capital_used <= 1100


def test_allocator_prefers_capital_efficiency_when_money_is_tight():
    """With 1000 gp, two items at 90+80 beat one at 100."""
    a = PF.allocate(_pool(), capital=1000, slots=8)
    assert a.gp_per_hour == pytest.approx(170.0)


def test_allocator_drops_low_win_rate_items():
    """The Black chinchompa case: a high rate earned on a coin-flip win rate."""
    pool = _pool(win_rate=[0.40, 0.9, 0.9, 0.9])
    a = PF.allocate(pool, capital=1e9, slots=8, min_win_rate=0.6)
    assert 1 not in set(a.items["item_id"]), "kept an item with a 40% win rate"


def test_allocator_returns_empty_rather_than_guessing():
    a = PF.allocate(_pool(gp_per_hour=[-1.0, -1.0, -1.0, -1.0]), capital=1e9)
    assert a.items.empty and a.gp_per_hour == 0


def test_capital_curve_is_monotone_and_flattens():
    """More gold may never reduce the rate, and eventually stops helping."""
    curve = PF.capital_curve(_pool(), slots=8, points=(100.0, 1e3, 1e4, 1e6, 1e9))
    rates = curve["gp_per_hour"].to_numpy()
    assert np.all(np.diff(rates) >= -1e-9), "more capital lowered the rate"
    assert rates[-1] == pytest.approx(rates[-2]), "rate never saturated"


# ------------------------------------------------------------------------ swing
def test_swing_execution_modes_are_ordered():
    """Crossing the spread can never beat mid, which can never beat patient."""
    n = 120
    rng = np.random.default_rng(11)
    px = 1000 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    df = pd.DataFrame({
        "item_id": 1, "d": pd.date_range("2025-01-01", periods=n, freq="D"),
        "hi": px * 1.05, "lo": px * 0.95, "hv": 1e6, "lv": 1e6,
        "name": "x", "buy_limit": 1e6,
    })
    finals = {}
    for ex in ("cross", "mid", "patient"):
        p = SW.SwingParams(lookback=10, execution=ex, signal="spread", min_daily_value=0)
        finals[ex] = SW.summarise(SW.run(df, 1e9, p))["final"]
    assert finals["cross"] <= finals["mid"] <= finals["patient"] + 1e-6


def test_anti_trap_cap_limits_assumed_capture():
    """A single blowout day must not be tradeable as if it were normal."""
    n = 80
    hi = np.full(n, 1020.0)
    lo = np.full(n, 1000.0)
    hi[70] = 5000.0                       # the Mint cake day
    lo[70] = 500.0
    df = pd.DataFrame({
        "item_id": 1, "d": pd.date_range("2025-01-01", periods=n, freq="D"),
        "hi": hi, "lo": lo, "hv": 1e6, "lv": 1e6, "name": "x", "buy_limit": 1e6,
    })
    df["exempt"] = False
    sig = SW.build_signals(df, SW.SwingParams(lookback=10))
    bar = next(r for r in sig.itertuples() if r.Index == 70)
    capped = SW._prices(bar, SW.SwingParams(execution="patient", max_capture_vs_typical=2.0))
    uncapped = SW._prices(bar, SW.SwingParams(execution="cross"))
    assert capped[1] - capped[0] < (uncapped[0] - uncapped[1]) / 2


# ------------------------------------------------------------- clock and coins
def test_offers_are_whole_coins():
    """201.2 / 204.6 looks like a 3.4 gp spread. Nobody can offer those prices:
    202 and 204 leave 2 gp, and the tax on 204 is 4."""
    n = 200
    res = backtest_item(_bars(np.full(n, 204.6), np.full(n, 201.2), hv=np.full(n, 5000),
                              lv=np.full(n, 5000)), 1, "x", 30_000, FillAssumptions())
    assert res.units_bought == 0
    res = backtest_item(_bars(np.full(n, 220.6), np.full(n, 201.2), hv=np.full(n, 5000),
                              lv=np.full(n, 5000)), 1, "x", 30_000, FillAssumptions())
    assert res.units_sold > 0
    # 202 to buy, 220 to sell, 4 of tax
    assert res.realised_gp == pytest.approx(res.units_sold * (220 - 202 - 4))


def test_a_buy_that_ends_after_a_one_sided_bar_is_still_sold_at_the_ask():
    n = 120
    hi, lo = np.full(n, 1100.0), np.full(n, 1000.0)
    hi[60::2] = np.nan                       # every other bar nobody instant-bought
    res = backtest_item(_bars(hi, lo, hv=np.where(np.isnan(hi), 0, 400), lv=np.full(n, 400)),
                        1, "x", 60, FillAssumptions(participation=0.1))
    assert res.round_trips > 1
    assert res.winning_trips == res.round_trips
    assert res.realised_gp == pytest.approx(res.units_sold * (1100 - 1000 - 22))


def test_a_quiet_item_is_scored_per_hour_not_per_trade():
    """The same trades spread over three times the time earn a third per hour."""
    start = pd.Timestamp("2026-10-05", tz="UTC")
    n = 288
    base = _bars(np.full(n, 1100.0), np.full(n, 1000.0), hv=np.full(n, 100), lv=np.full(n, 100))
    base = base.assign(name="x", buy_limit=1e9, item_id=1)
    busy = base.assign(interval_start=pd.date_range(start, periods=n, freq="5min"))
    quiet = base.assign(interval_start=pd.date_range(start, periods=n, freq="15min"))
    a = FillAssumptions(min_exit_flow_share=0.0)
    r_busy = BT.run_items(busy, a).iloc[0]
    r_quiet = BT.run_items(quiet, a).iloc[0]
    assert r_busy["hours"] == pytest.approx(24.0)
    assert r_quiet["hours"] == pytest.approx(71.8, abs=0.1)
    assert 0 < r_quiet["gp_per_hour"] < 0.5 * r_busy["gp_per_hour"]


def test_the_spread_signal_does_not_buy_todays_blowout():
    n = 60
    d = pd.date_range("2025-07-01", periods=n, freq="D")
    df = pd.DataFrame({"item_id": 1, "d": d, "hi": 1005.0, "lo": 1000.0, "hv": 1e6, "lv": 1e6,
                       "name": "x", "buy_limit": 1000.0})
    df.loc[40, "hi"] = 1100.0
    res = SW.run(df, 1e8, SW.SwingParams(signal="spread", execution="patient", lookback=10))
    assert res["trades"].empty


def test_bonds_are_not_a_flip():
    assert "Old school bond" in NOT_RESELLABLE
