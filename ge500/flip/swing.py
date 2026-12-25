"""Position trading over daily bars — the lane that can absorb real capital.

Market making (see `backtest.py`) saturates: measured out-of-sample it earns
about 107k gp/hour (docs/FLIPPING.md) and stops improving once a few million gp
are deployed, because the binding constraints are the eight Grand Exchange offer
slots and the four-hour buy limits, not your bankroll. No amount of gold raises that number.

To deploy billions you have to hold positions for days and earn a directional
return rather than a spread. That is a different strategy with a different risk
profile, and this module tests it over the daily history that has prices for both sides.

How orders execute is a named choice (`SwingParams.execution`), because it decides
every result. The default, "mid", trades at the midpoint: it shows whether the
signal predicts anything and can't be achieved in practice. "cross" is the
pessimistic one: it buys at the instant-buy benchmark and sells at the instant-sell
benchmark, so every round trip pays the full spread. All of them pay the sale tax
of the day (1%, 2% from 29 May 2025).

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
    #   "mid"     both legs at the midpoint, less the sale tax. Leaves out the
    #             spread, so it shows the signal's direction; not achievable in practice, but it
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

    # The same for the price itself. On 2026-03-21 a thousand Antifire mix(1), worth about 230 gp each, changed
    # hands at 287,000. An order that was standing there fills at its own price, not at that one. So a sale gets at
    # most this many times the item's median price of the last week, and a purchase above that doesn't happen.
    # Below it the simulation gets no help either: it pays at least the median divided by this.
    max_jump: float = 2.0

    # Two-sided days an item must already have behind it before it may be bought. Counted as of each day,
    # so an item that later goes quiet is still in the running while it trades.
    min_history_days: int = 60

    def describe(self) -> str:
        return (f"{self.signal}, lookback {self.lookback}d, entry z {self.entry_z}, "
                f"exit z {self.exit_z}, stop {self.stop_loss:.0%}, "
                f"max hold {self.max_hold_days}d, {self.slots} slots, "
                f"participation {self.participation:.0%}, "
                f"execution at {self.execution}")


# From here on the daily history has both prices for nearly every item. Before it there are only 130 to 520 of
# about 3,900, so a test that starts earlier hardly trades, and its yearly return is spread over empty months.
BOTH_SIDES_FROM = "2025-09-01"


def load_daily(conn, start: str = BOTH_SIDES_FROM) -> pd.DataFrame:
    """Daily two-sided bars of every item, also of those that stopped trading later (see min_history_days).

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
    df = df.reset_index(drop=True)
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
    df["seen_days"] = g.cumcount()          # two-sided days before this one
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
    # The usual day, not the average one: a single freak day must not make a dead item look busy for a month.
    df["liq"] = g["value"].shift(1).groupby(df["item_id"]).transform(
        lambda s: s.rolling(p.lookback, min_periods=5).median())
    df["usual"] = prev.groupby(df["item_id"]).transform(lambda s: s.rolling(7, min_periods=3).median())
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
    # An item whose typical spread is zero or not known yet gets no capture at all: both ways at the middle.
    typ = getattr(bar, "typ_spread", np.nan)
    typ = float(typ) if np.isfinite(typ) and typ > 0 else 0.0
    allowed = mid * (typ * p.max_capture_vs_typical) / 2.0
    return max(lo, mid - allowed), min(hi, mid + allowed)


def _held_to_usual(bar, buy: float, sell: float, p: SwingParams) -> tuple[float, float]:
    """The prices of `_prices` on a day when the item jumps: (0 if a buy order wouldn't fill, what a sale gets)."""
    usual = float(getattr(bar, "usual", np.nan))
    if not np.isfinite(usual) or usual <= 0:
        return buy, sell
    buy = 0.0 if buy > usual * p.max_jump else max(buy, usual / p.max_jump)
    return buy, min(sell, usual * p.max_jump)


def _capacity(bar, p: SwingParams, side: str) -> float:
    """Units one order can fill in a day: our share of the flow that can fill it, not of both sides together.

    A resting buy offer is filled by instant-sells, a resting sell offer by instant-buys. Crossing the spread
    takes part in the flow of its own side. At the middle either could be short, so the thinner side counts."""
    hv, lv = float(bar.hv), float(bar.lv)
    if p.execution == "patient":
        flow = lv if side == "buy" else hv
    elif p.execution == "cross":
        flow = hv if side == "buy" else lv
    else:
        flow = min(hv, lv)
    return float(np.floor(flow * p.participation))


def _entry_rank(day: pd.DataFrame, p: SwingParams) -> pd.DataFrame:
    """Candidates for today, best first. Uses only shifted columns."""
    ok = (day["liq"].fillna(0) >= p.min_daily_value) & (day["seen_days"] >= p.min_history_days)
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
    trip = 0

    for d, day in df.groupby("d", sort=True):
        by_id = {int(r.item_id): r for r in day.itertuples()}

        # --- exits first, so the slot can be reused the same day -------------
        for iid in list(positions):
            pos = positions[iid]
            bar = by_id.get(iid)
            pos["held"] += 1
            if bar is None:
                continue                      # nobody traded both ways: nothing to sell into
            _, px = _held_to_usual(bar, *_prices(bar, p), p)
            # Decided on what was known last night: the price this position could have been sold for on the last
            # day it traded. Today's average is only known when today is over, so it can't be the reason to sell.
            known = pos["known_px"]
            net = known - float(ge_tax(known, bool(bar.exempt), when=d))
            z_now = bar.z if np.isfinite(bar.z) else 0.0
            hit_target = (z_now >= p.exit_z) if p.signal == "reversion" else (net > pos["entry_px"])
            reason = ("stop" if known / pos["entry_px"] - 1.0 <= p.stop_loss else
                      "time" if pos["held"] >= p.max_hold_days else
                      "target" if hit_target else None)
            pos["known_px"], pos["last_lo"] = px, float(bar.lo)
            if reason is None:
                continue
            # A stop doesn't make buyers appear: every exit is held to our share of the day's flow.
            qty = min(pos["units"], _capacity(bar, p, "sell"))
            if qty <= 0:
                continue
            tax = float(ge_tax(px, bool(bar.exempt), when=d)) * qty
            proceeds = qty * px - tax
            cost = qty * pos["entry_px"]
            cash += proceeds
            pos["units"] -= qty
            trades.append({"d": d, "item_id": iid, "name": bar.name, "side": "sell",
                           "qty": qty, "px": px, "pnl": proceeds - cost,
                           "held": pos["held"], "reason": reason, "trip": pos["trip"],
                           "closed": pos["units"] <= 0})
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
                px, sell_px = _held_to_usual(cand, *_prices(cand, p), p)
                if px <= 0:
                    continue
                # Three independent caps, all real: the four-hour buy limit, the
                # share of the day's flow we allow ourselves, and the cash we
                # are willing to put in one slot.
                limit_cap = float(cand.buy_limit) * BUY_LIMIT_WINDOWS_PER_DAY
                flow_cap = _capacity(cand, p, "buy")
                cash_cap = np.floor((cash / max(free, 1)) / px)
                qty = float(min(limit_cap, flow_cap, cash_cap))
                if qty <= 0:
                    continue
                cost = qty * px
                if cost > cash:
                    continue
                cash -= cost
                trip += 1
                positions[iid] = {"units": qty, "entry_px": px, "held": 0, "entry_d": d, "name": cand.name,
                                  "known_px": sell_px, "last_lo": float(cand.lo), "trip": trip}
                trades.append({"d": d, "item_id": iid, "name": cand.name, "side": "buy",
                               "qty": qty, "px": px, "pnl": 0.0, "held": 0,
                               "reason": "entry", "trip": trip, "closed": False})
                free -= 1

        # --- mark to market ---------------------------------------------------
        held_value = 0.0
        for iid, pos in positions.items():
            bar = by_id.get(iid)
            # On a day without two-sided trade: the last price seen, not the price paid, which would hide a loss.
            px = float(bar.lo) if bar is not None else pos["last_lo"]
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
    # One round trip is one position from purchase to the last unit sold, however many days the selling took.
    sells = tr[tr["side"] == "sell"] if not tr.empty else pd.DataFrame()
    trips = (sells.groupby("trip").agg(pnl=("pnl", "sum"), held=("held", "max"), closed=("closed", "any"))
             if len(sells) else pd.DataFrame({"pnl": [], "held": [], "closed": []}))
    trips = trips[trips["closed"].astype(bool)]
    return {
        "days": days, "years": round(years, 2),
        "start": cap, "final": eq[-1],
        "total_return": total, "cagr": cagr,
        "max_drawdown": float(dd.min()),
        "sharpe_daily_annualised": float(np.nanmean(daily_ret) / np.nanstd(daily_ret) * np.sqrt(365))
        if len(daily_ret) > 2 and np.nanstd(daily_ret) > 0 else float("nan"),
        "round_trips": len(trips),
        "win_rate": float((trips["pnl"] > 0).mean()) if len(trips) else float("nan"),
        "avg_hold_days": float(trips["held"].mean()) if len(trips) else float("nan"),
        "gp_per_day": (eq[-1] - cap) / days,
        "pct_days_invested": float((curve["positions"] > 0).mean()),
    }
