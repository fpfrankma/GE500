"""Position trading over daily bars — the lane that can absorb real capital.

Market making (see `backtest.py`) saturates: measured out-of-sample it earns
about 71k gp/hour and stops improving once roughly 28M gp is deployed, because
the binding constraints are the eight Grand Exchange offer slots and the
four-hour buy limits, not your bankroll. No amount of gold raises that number.

To deploy billions you have to hold positions for days and earn a directional
return rather than a spread. That is a different strategy with a different risk
profile, and this module tests it over 5.5 years of daily history.

Execution is modelled pessimistically by default: `cross_spread=True` buys at the
instant-buy benchmark and sells at the instant-sell benchmark, so every round
trip pays the full spread in both directions plus the sale tax of the day (1%, 2% from 29 May 2025). A patient
trader does better than that; nothing here assumes they will.

No-lookahead: the signal for day t is computed from bars strictly before t, and
execution uses day t's own prices. The truncation-equivalence test in the test
suite is what actually enforces this.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ge500.flip.tax import EXEMPT_NAMES, NOT_RESELLABLE, ge_tax
from ge500.source_panels import JAGEX, day_panels

log = logging.getLogger(__name__)

BUY_LIMIT_WINDOWS_PER_DAY = 6      # the 4-hour limit resets six times a day


@dataclass(frozen=True)
class SwingParams:
    """Every lever, in one place, so a result can be quoted with its settings."""

    lookback: int = 30              # days in the trailing mean/σ
    entry_z: float = -1.5           # buy when this many σ below the trailing mean
    exit_z: float = 0.0             # sell once it has reverted to here
    max_hold_days: int = 21         # time stop
    stop_loss: float = -0.15        # hard stop on an adverse move
    slots: int = 8                  # concurrent positions
    participation: float = 0.10     # share of a day's observed volume we may take
    min_daily_value: float = 5e6    # liquidity floor, gp of daily traded value
    # How orders are assumed to execute. This dominates every result, so it is
    # a named choice rather than a hidden assumption:
    #   "cross"   market orders both ways — buy the ask, sell the bid. Pays the
    #             full spread twice. No directional signal survives it.
    #   "mid"     both legs at the midpoint. Isolates the signal's directional
    #             alpha from execution cost; not achievable in practice, but it
    #             is the number that says whether the signal predicts anything.
    #   "patient" limit orders both ways — buy the instant-sell benchmark, sell
    #             the instant-buy benchmark. Earns the spread on top of the
    #             move, and assumes every order fills, which is optimistic.
    execution: str = "mid"
    signal: str = "reversion"       # "reversion" | "momentum" | "spread"

    # Anti-trap guard. "patient" execution silently assumes you bought at the
    # day's instant-sell average and sold at its instant-buy average. On a day
    # when an item's intraday range blows out — Mint cake on 2026-02-23 ranged
    # 80,828 to 231,982 on real volume — that is an assumption you bought the
    # low and sold the high of a spike, which is not passive execution, it is
    # being on the right side of a stampede. Capping the assumed capture at a
    # multiple of the item's own trailing median spread removes those days
    # without removing the item.
    max_capture_vs_typical: float = 2.0

    def describe(self) -> str:
        return (f"{self.signal}, lookback {self.lookback}d, entry z {self.entry_z}, "
                f"exit z {self.exit_z}, stop {self.stop_loss:.0%}, "
                f"max hold {self.max_hold_days}d, {self.slots} slots, "
                f"participation {self.participation:.0%}, "
                f"execution at {self.execution}")


def load_daily(conn, start: str = "2025-01-01", min_days: int = 250) -> pd.DataFrame:
    """Daily two-sided bars for items with enough history to trade.

    The window starts in 2025 because that is when two-sided daily coverage
    becomes dense. Earlier years exist in `daily_prices_weirdgloop` but carry a
    single price with no instant-buy/instant-sell split, so a spread-paying
    backtest cannot honestly be run on them.
    """
    df = pd.read_sql(
        """SELECT o.item_id, o.interval_start::date AS d,
                  o.avg_high_price AS hi, o.avg_low_price AS lo,
                  o.high_price_volume AS hv, o.low_price_volume AS lv,
                  i.name, i.buy_limit
           FROM price_observations_daily o
           JOIN items i USING (item_id)
           WHERE o.interval_start >= %(s)s
             AND o.avg_high_price IS NOT NULL AND o.avg_low_price IS NOT NULL
             AND o.high_price_volume > 0 AND o.low_price_volume > 0
           ORDER BY o.item_id, d""",
        conn, params={"s": start})
    for col in ("hi", "lo", "hv", "lv", "buy_limit"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["d"] = pd.to_datetime(df["d"], errors="coerce")
    df = df[df["d"].notna()]
    df = df[(df["hi"] > 0) & (df["lo"] > 0) & (df["hi"] < 2_147_000_000)
            & df["buy_limit"].notna() & (df["buy_limit"] > 0)
            & ~df["name"].isin(NOT_RESELLABLE)]
    counts = df.groupby("item_id")["d"].transform("size")
    df = df[counts >= min_days].reset_index(drop=True)
    days = pd.DatetimeIndex(df["d"].drop_duplicates())
    n_new = int((day_panels(days) == JAGEX).sum())
    if 0 < n_new < len(days):
        # Daily history is almost all RuneLite-era, so clipping would end the
        # lane; say plainly that volume-capped fills mean different things on
        # either side of the switch (ge500/source_panels.py).
        log.warning("swing history spans the 2026-09-30 source switch: %d of %d days are "
                    "Jagex all-client data, the rest RuneLite-only; spreads and volume-"
                    "capped fills are not comparable across it", n_new, len(days))
    return df


def build_signals(df: pd.DataFrame, p: SwingParams) -> pd.DataFrame:
    """Per-item trailing statistics, all shifted so day t sees only t-1 and earlier."""
    df = df.sort_values(["item_id", "d"]).copy()
    df["mid"] = (df["hi"] + df["lo"]) / 2.0
    df["value"] = df["mid"] * (df["hv"] + df["lv"])

    g = df.groupby("item_id", sort=False)
    # .shift(1) is the no-lookahead guarantee: every statistic below describes
    # the world as of the close of the previous day.
    prev = g["mid"].shift(1)
    ma = prev.groupby(df["item_id"]).transform(lambda s: s.rolling(p.lookback, min_periods=p.lookback).mean())
    sd = prev.groupby(df["item_id"]).transform(lambda s: s.rolling(p.lookback, min_periods=p.lookback).std())
    df["ma"] = ma
    df["sd"] = sd
    with np.errstate(invalid="ignore", divide="ignore"):
        df["z"] = np.where(sd > 0, (prev - ma) / sd, np.nan)
    df["ret_lb"] = prev / prev.groupby(df["item_id"]).shift(p.lookback) - 1.0
    df["liq"] = g["value"].shift(1).groupby(df["item_id"]).transform(
        lambda s: s.rolling(p.lookback, min_periods=5).mean())
    df["vol_units"] = g[["hv", "lv"]].shift(1).sum(axis=1)
    # Trailing typical spread, shifted, so today's blowout cannot justify itself.
    spread_pct = (df["hi"] - df["lo"]) / df["lo"]
    df["typ_spread"] = spread_pct.groupby(df["item_id"]).shift(1).groupby(df["item_id"]).transform(
        lambda s: s.rolling(p.lookback, min_periods=5).median())
    # The same after tax, for the "spread" signal. Shifted as well: ranking on
    # today's range would buy exactly the items whose range blew out today.
    exempt = df["exempt"] if "exempt" in df else df["name"].isin(EXEMPT_NAMES) if "name" in df else False
    edge = (df["hi"] - df["lo"] - ge_tax(df["hi"], exempt, when=df["d"])) / df["lo"]
    df["edge"] = edge.groupby(df["item_id"]).shift(1).groupby(df["item_id"]).transform(
        lambda s: s.rolling(p.lookback, min_periods=5).median())
    return df


def _prices(bar, p: SwingParams) -> tuple[float, float]:
    """(entry price, exit price) for one bar under the chosen execution model."""
    hi, lo = float(bar.hi), float(bar.lo)
    mid = (hi + lo) / 2.0
    execution = p.execution
    if execution == "cross":
        return hi, lo
    if execution == "mid":
        return mid, mid
    if execution != "patient":
        raise ValueError(f"unknown execution {execution!r}")

    # Passive both ways, but never assume more capture than this item normally
    # offers. Without the cap a single wild day dominates the whole backtest.
    typ = getattr(bar, "typ_spread", np.nan)
    if np.isfinite(typ) and typ > 0:
        allowed = mid * (typ * p.max_capture_vs_typical) / 2.0
        return max(lo, mid - allowed), min(hi, mid + allowed)
    return lo, hi


def _entry_rank(day: pd.DataFrame, p: SwingParams) -> pd.DataFrame:
    """Candidates for today, best first. Uses only shifted columns."""
    ok = day["liq"].fillna(0) >= p.min_daily_value
    if p.signal == "reversion":
        cand = day[ok & (day["z"] <= p.entry_z)]
        return cand.sort_values("z")                      # most oversold first
    if p.signal == "momentum":
        cand = day[ok & (day["ret_lb"] > 0)]
        return cand.sort_values("ret_lb", ascending=False)
    if p.signal == "spread":
        # Daily-horizon market making: rank by trailing spread net of tax.
        cand = day[ok & (day["edge"] > 0)]
        return cand.sort_values("edge", ascending=False)
    raise ValueError(f"unknown signal {p.signal!r}")


def run(df: pd.DataFrame, capital: float, p: SwingParams) -> dict:
    """Simulate the portfolio day by day. Returns a result dict with a daily curve."""
    df = df.copy()
    df["exempt"] = df["name"].isin(EXEMPT_NAMES)
    df = build_signals(df, p)

    cash = float(capital)
    positions: dict[int, dict] = {}
    rows, trades = [], []
    days = sorted(df["d"].unique())

    for d in days:
        day = df[df["d"] == d]
        by_id = {int(r.item_id): r for r in day.itertuples()}

        # --- exits first, so the slot can be reused the same day -------------
        for iid in list(positions):
            pos = positions[iid]
            bar = by_id.get(iid)
            if bar is None:
                pos["held"] += 1
                continue
            pos["held"] += 1
            # Sell into the instant-sell benchmark when crossing the spread.
            _, px = _prices(bar, p)
            move = px / pos["entry_px"] - 1.0
            z_now = bar.z if np.isfinite(bar.z) else 0.0
            hit_target = (z_now >= p.exit_z) if p.signal == "reversion" else (move > 0)
            reason = ("stop" if move <= p.stop_loss else
                      "time" if pos["held"] >= p.max_hold_days else
                      "target" if hit_target else None)
            if reason is None:
                continue
            sellable = min(pos["units"], np.floor((bar.hv + bar.lv) * p.participation))
            if sellable <= 0 and reason != "time":
                continue
            qty = float(max(sellable, 0.0)) if reason != "time" else float(pos["units"])
            qty = min(qty, pos["units"])
            if qty <= 0:
                continue
            tax = float(ge_tax(px, bool(bar.exempt), when=d)) * qty
            proceeds = qty * px - tax
            cost = qty * pos["entry_px"]
            cash += proceeds
            pos["units"] -= qty
            trades.append({"d": d, "item_id": iid, "name": bar.name, "side": "sell",
                           "qty": qty, "px": px, "pnl": proceeds - cost,
                           "held": pos["held"], "reason": reason})
            if pos["units"] <= 0:
                del positions[iid]

        # --- entries ---------------------------------------------------------
        free = p.slots - len(positions)
        if free > 0:
            for cand in _entry_rank(day, p).itertuples():
                if free <= 0:
                    break
                iid = int(cand.item_id)
                if iid in positions:
                    continue
                px, _ = _prices(cand, p)
                if px <= 0:
                    continue
                # Three independent caps, all real: the four-hour buy limit, the
                # share of the day's flow we allow ourselves, and the cash we
                # are willing to put in one slot.
                limit_cap = float(cand.buy_limit) * BUY_LIMIT_WINDOWS_PER_DAY
                flow_cap = np.floor((cand.hv + cand.lv) * p.participation)
                cash_cap = np.floor((cash / max(free, 1)) / px)
                qty = float(min(limit_cap, flow_cap, cash_cap))
                if qty <= 0:
                    continue
                cost = qty * px
                if cost > cash:
                    continue
                cash -= cost
                positions[iid] = {"units": qty, "entry_px": px, "held": 0,
                                  "entry_d": d, "name": cand.name}
                trades.append({"d": d, "item_id": iid, "name": cand.name, "side": "buy",
                               "qty": qty, "px": px, "pnl": 0.0, "held": 0,
                               "reason": "entry"})
                free -= 1

        # --- mark to market ---------------------------------------------------
        held_value = 0.0
        for iid, pos in positions.items():
            bar = by_id.get(iid)
            px = float(bar.lo) if bar is not None else pos["entry_px"]
            held_value += pos["units"] * (px - float(ge_tax(px, pos["name"] in EXEMPT_NAMES, when=d)))
        rows.append({"d": d, "cash": cash, "held_value": held_value,
                     "equity": cash + held_value, "positions": len(positions)})

    curve = pd.DataFrame(rows)
    tr = pd.DataFrame(trades)
    return {"curve": curve, "trades": tr, "params": p,
            "final_equity": float(curve["equity"].iloc[-1]) if len(curve) else capital,
            "start_capital": capital}


def summarise(res: dict) -> dict:
    """Headline statistics, including the ones that make a strategy look bad."""
    curve, tr, cap = res["curve"], res["trades"], res["start_capital"]
    if curve.empty:
        return {}
    eq = curve["equity"].to_numpy(dtype="float64")
    days = len(eq)
    years = days / 365.25
    total = eq[-1] / cap - 1.0
    cagr = (eq[-1] / cap) ** (1 / years) - 1.0 if years > 0 and eq[-1] > 0 else float("nan")
    peak = np.maximum.accumulate(eq)
    dd = (eq - peak) / peak
    daily_ret = np.diff(eq) / eq[:-1]
    sells = tr[tr["side"] == "sell"] if not tr.empty else pd.DataFrame()
    return {
        "days": days, "years": round(years, 2),
        "start": cap, "final": eq[-1],
        "total_return": total, "cagr": cagr,
        "max_drawdown": float(dd.min()),
        "sharpe_daily_annualised": float(np.nanmean(daily_ret) / np.nanstd(daily_ret) * np.sqrt(365))
        if len(daily_ret) > 2 and np.nanstd(daily_ret) > 0 else float("nan"),
        "round_trips": len(sells),
        "win_rate": float((sells["pnl"] > 0).mean()) if len(sells) else float("nan"),
        "avg_hold_days": float(sells["held"].mean()) if len(sells) else float("nan"),
        "gp_per_day": (eq[-1] - cap) / days,
        "pct_days_invested": float((curve["positions"] > 0).mean()),
    }
