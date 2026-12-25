"""Tests for the flipping research package.

The important ones are the no-lookahead tests. Everything this package claims
rests on the simulation being causal, and that is a property you can only trust
if it is mechanically checked: run the backtest on data truncated at bar T and
it must produce exactly what the full run produced up to bar T. If any decision
peeked at a future bar, the two diverge.
"""

from __future__ import annotations

from argparse import Namespace
from itertools import combinations

import numpy as np
import pandas as pd
import pytest

from ge500.flip import backtest as BT
from ge500.flip import cli as CLI
from ge500.flip import portfolio as PF
from ge500.flip import screen as SCR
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
    a = FillAssumptions(participation=1.0, limit_window_bars=window)
    for windows in (1, 2, 5):                       # a window even a few bars short would fit in one more limit
        n = windows * window
        bars = _bars(np.full(n, 11_000.0), np.full(n, 10_000.0), hv=np.full(n, 1e9), lv=np.full(n, 1e9))
        assert backtest_item(bars, 1, "x", limit, a).units_bought == limit * windows


def test_leftover_inventory_is_marked_not_ignored():
    """Price collapses while nobody buys any more: the loss must appear, not hide."""
    n = 60
    hi = np.concatenate([np.full(n // 2, 11_000.0), np.full(n // 2, 1_000.0)])
    lo = np.concatenate([np.full(n // 2, 10_000.0), np.full(n // 2, 900.0)])
    hv = np.concatenate([np.full(n // 2, 100.0), np.zeros(n // 2)])
    res = backtest_item(_bars(hi, lo, hv=hv, lv=np.full(n, 1000.0)), 1, "x", 10_000,
                        FillAssumptions(participation=0.5, max_hold_bars=10_000))
    assert res.end_units > 0
    assert res.unrealised_gp == pytest.approx(res.end_units * (900 - ge_tax(900)) - res.end_inventory_cost)
    assert res.unrealised_gp < 0 and res.total_gp == pytest.approx(res.realised_gp + res.unrealised_gp)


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
    res = SW.run(df, 1e8, SW.SwingParams(signal="spread", execution="patient", lookback=10,
                                              min_history_days=0))
    assert res["trades"].empty


def test_bonds_are_not_a_flip():
    assert "Old school bond" in NOT_RESELLABLE


# ------------------------------------------------------ quotes, volumes and history
def test_quotes_come_from_the_bar_before():
    """Bar 1 is cheaper than bar 0. An offer placed in bar 1 can only know bar 0's price."""
    hi, lo = np.full(3, 1100.0), np.full(3, 1000.0)
    hi[1:], lo[1:] = 1050.0, 900.0
    res = backtest_item(_bars(hi, lo), 1, "x", 10_000, FillAssumptions(participation=0.1))
    assert res.units_bought > 0
    assert res.peak_inventory_value / res.peak_units == pytest.approx(1000.0)


def test_a_time_stop_cannot_sell_more_than_the_market_buys():
    """10,000 units bought from a rush of sellers, then five trades a bar. Our tenth of five is nobody."""
    n = 120
    hv, lv = np.full(n, 5.0), np.full(n, 5.0)
    lv[1:3] = 100_000.0
    res = backtest_item(_bars(np.full(n, 10_900.0), np.full(n, 10_000.0), hv=hv, lv=lv), 1, "x", 10_000,
                        FillAssumptions(participation=0.1, max_hold_bars=48, min_exit_flow_share=0.0))
    assert res.units_bought == 10_000
    assert res.units_sold == 0 and res.end_units == 10_000
    assert res.unrealised_gp == pytest.approx(-10_000 * 200)          # the sale tax it still has to pay


def _days(n=40, **over) -> pd.DataFrame:
    base = {"item_id": 1, "d": pd.date_range("2025-07-01", periods=n, freq="D"), "hi": 1000.0, "lo": 1000.0,
            "hv": 1e4, "lv": 1e4, "name": "x", "buy_limit": 1e6}
    return pd.DataFrame({**base, **over})


def _swing(df, monkeypatch, buy_on, capital=1e6, **params):
    """Run the swing engine with a purchase forced on one day, so that a test decides only what follows."""
    def only_then(day, p):
        return day if day["d"].iloc[0] == pd.Timestamp(buy_on) else day.iloc[0:0]
    monkeypatch.setattr(SW, "_entry_rank", only_then)
    p = SW.SwingParams(**{"signal": "momentum", "execution": "mid", "lookback": 5, "slots": 1, **params})
    return SW.run(df, capital, p)


def test_a_day_without_trade_keeps_the_last_price_not_the_cost(monkeypatch):
    df = _days()
    df.loc[11:, ["hi", "lo"]] = 900.0
    df = df.drop(index=[13, 14])
    other = _days(item_id=2, name="y")                   # keeps the missing days in the calendar
    res = _swing(pd.concat([df, other]), monkeypatch, "2025-07-11", stop_loss=-0.5, max_hold_days=99)
    curve = res["curve"].set_index("d")["equity"]
    assert curve["2025-07-14"] == pytest.approx(curve["2025-07-13"])
    assert curve["2025-07-14"] < 0.95e6


def test_selling_over_several_days_is_one_round_trip(monkeypatch):
    df = _days()
    df.loc[12:, ["hi", "lo"]] = 1100.0
    df.loc[12:, ["hv", "lv"]] = 1000.0                   # 100 units a day of the 1,000 held
    res = _swing(df, monkeypatch, "2025-07-11")
    assert len(res["trades"].query("side == 'sell'")) == 10
    s = SW.summarise(res)
    assert s["round_trips"] == 1 and s["win_rate"] == 1.0


def test_a_target_is_decided_on_yesterdays_price(monkeypatch):
    """One good day, then back. The average of the good day is only known when the day is over."""
    df = _days()
    df.loc[12, ["hi", "lo"]] = 1100.0
    sold = _swing(df, monkeypatch, "2025-07-11")["trades"].query("side == 'sell'")
    assert sold["d"].iloc[0] == pd.Timestamp("2025-07-14")
    assert sold["px"].iloc[0] == 1000.0


def test_a_target_has_to_pay_the_tax(monkeypatch):
    df = _days()
    df.loc[12:, ["hi", "lo"]] = 1015.0                   # 15 up, 20 of tax
    sold = _swing(df, monkeypatch, "2025-07-11")["trades"].query("side == 'sell'")
    assert set(sold["reason"]) == {"time"}


def test_an_order_fills_from_one_side_of_the_flow(monkeypatch):
    """10,000 instant-buys and 100 instant-sells: a resting buy offer sees the 100."""
    df = _days(hi=1050.0, hv=10_000.0, lv=100.0)
    for execution, units in (("patient", 10), ("mid", 10), ("cross", 1000)):
        res = _swing(df, monkeypatch, "2025-07-11", capital=1e9, execution=execution)
        assert res["trades"].iloc[0]["qty"] == units, execution


def test_no_exit_is_bigger_than_the_days_flow(monkeypatch):
    df = _days()
    df.loc[11:, ["hv", "lv"]] = 50.0
    sold = _swing(df, monkeypatch, "2025-07-11", max_hold_days=5)["trades"].query("side == 'sell'")
    assert len(sold) and sold["qty"].max() <= 5


def test_an_item_without_a_usual_spread_gets_no_capture():
    df = _days(hi=5.0, lo=5.0)
    df.loc[30, "hi"] = 6.0
    df["exempt"] = False
    sig = SW.build_signals(df, SW.SwingParams(lookback=10))
    assert SW._prices(next(sig.iloc[[30]].itertuples()), SW.SwingParams(execution="patient")) == (5.5, 5.5)


def test_history_is_counted_as_of_the_day():
    """An item that later goes quiet can still be bought while it trades, but not before it has a history."""
    df = _days(100, hi=1100.0)
    p = SW.SwingParams(signal="spread", execution="patient", lookback=5, min_daily_value=0, min_history_days=60)
    bought = SW.run(df, 1e8, p)["trades"].query("side == 'buy'")
    assert bought["d"].min() == pd.Timestamp("2025-07-01") + pd.Timedelta(days=60)


def test_allocator_is_never_worse_with_more_capital():
    pool = _pool(gp_per_hour=[100.0, 60.0, 5.0, 1.0], capital_required=[950.0, 500.0, 500.0, 5000.0])
    assert PF.allocate(pool, capital=950, slots=2).gp_per_hour == 100
    assert PF.allocate(pool, capital=1000, slots=2).gp_per_hour == 100


@pytest.mark.parametrize("seed", range(6))
def test_allocator_matches_trying_every_basket(seed):
    rng = np.random.default_rng(seed)
    n, slots, capital = 11, 4, 2000.0
    pool = pd.DataFrame({"item_id": range(n), "name": "x", "round_trips": 20, "win_rate": 0.9,
                         "gp_per_hour": rng.uniform(1, 100, n), "capital_required": rng.uniform(50, 1500, n)})
    best = max(sum(pool["gp_per_hour"][i] for i in c) for k in range(1, slots + 1)
               for c in combinations(range(n), k) if sum(pool["capital_required"][i] for i in c) <= capital)
    got = PF.allocate(pool, capital=capital, slots=slots)
    assert got.gp_per_hour == pytest.approx(best)
    assert got.capital_used <= capital and len(got.items) <= slots


def test_validate_can_pick_an_item_that_dies_later(monkeypatch, capsys):
    """Busy in the first half, gone in the second: a trader choosing at the split would have picked it."""
    start = pd.Timestamp("2026-10-05", tz="UTC")

    def item(iid, bars):
        b = _bars(np.full(bars, 11_000.0), np.full(bars, 10_000.0))
        return b.assign(item_id=iid, name=f"i{iid}", buy_limit=1000.0,
                        interval_start=pd.date_range(start, periods=bars, freq="5min"))
    late = item(2, 400).iloc[390:]                       # only there to fix the window's end
    everything = pd.concat([item(1, 190), late])
    monkeypatch.setattr(BT, "load_bars", lambda conn, hours, min_bars=200: BT.busy_enough(everything, min_bars))
    CLI.cmd_validate(None, Namespace(hours=48, participations=[0.1], capital=1e9, slots=8))
    assert "0/1" in capsys.readouterr().out


def test_the_screen_counts_the_hours_in_which_nothing_traded(monkeypatch):
    """Two trades in two days, both two-sided with a margin, is not a liquid item."""
    at = pd.date_range("2026-10-05", periods=576, freq="5min", tz="UTC")
    row = {"hi": 1100.0, "lo": 1000.0, "hv": 100.0, "lv": 100.0}
    rows = pd.concat([pd.DataFrame({"item_id": 1, "interval_start": at, "name": "busy", **row}),
                      pd.DataFrame({"item_id": 2, "interval_start": at[[5, 300]], "name": "rare", **row})])

    class Conn:
        def cursor(self): return self
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a): pass
        def fetchone(self): return (1_000_000,)
    monkeypatch.setattr(SCR.pd, "read_sql", lambda *a, **k: rows.copy())
    got = SCR.persistence(Conn()).set_index("item_id")
    assert got.loc[1, "two_sided_share"] == 1.0 and got.loc[1, "volume_per_bar"] == 200
    assert got.loc[2, "two_sided_share"] == pytest.approx(2 / 576)
    assert got.loc[2, "volume_per_bar"] == pytest.approx(400 / 576)


def _with_a_freak_day(at: int, days: int = 120, factor: float = 1000.0) -> pd.DataFrame:
    """One steady item with a 10% spread that sells a thousand times higher on a single day, on real volume."""
    d = pd.DataFrame({"item_id": 1, "name": "mix", "d": pd.date_range("2025-06-01", periods=days, freq="D"),
                      "hi": 1100.0, "lo": 1000.0, "hv": 100_000, "lv": 100_000, "buy_limit": 1000.0})
    d.loc[at, ["hi", "lo"]] *= factor
    return d


@pytest.mark.parametrize("execution", ["patient", "mid", "cross"])
def test_a_freak_day_neither_makes_nor_breaks_the_result(execution):
    """A sale gets at most twice the usual price, and nobody's standing order buys at a thousand times it."""
    p = SW.SwingParams(signal="spread", execution=execution, min_daily_value=1.0)
    for at in range(61, 95):          # whichever day of a trip it falls on
        trades = SW.run(_with_a_freak_day(at), 1e9, p)["trades"]
        assert len(trades) and trades["px"].max() <= 2 * 1050.0
    free = SW.SwingParams(signal="spread", execution=execution, min_daily_value=1.0, max_jump=1e9)
    assert max(SW.run(_with_a_freak_day(at), 1e9, free)["trades"]["px"].max() for at in range(61, 95)) > 1e5


def test_one_freak_day_does_not_make_a_dead_item_busy():
    d = _with_a_freak_day(80)
    d[["hv", "lv"]] = 2
    d.loc[80, ["hv", "lv"]] = 100_000
    sig = SW.build_signals(d, SW.SwingParams())
    assert sig["liq"].max() < 10_000
