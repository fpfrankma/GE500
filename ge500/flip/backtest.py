"""Market-making backtest over 5-minute bars.

Strategy under test (deliberately simple, so the result measures the MARKET and
not a clever overlay):

    At the open of bar t, quote a buy at the last instant-sell benchmark seen
    and a sell at the last instant-buy benchmark seen, in whole gp as the
    Exchange demands: the buy rounded up, the sell rounded down. A benchmark
    older than an offer's life (an hour by default) no longer opens a flip.
    Fill per the documented model. Hold inventory until the sell leg fills.
    Repeat.

Bars are clock time. An interval in which the item did not trade is a bar with
no volume, not a bar that never happened (see on_the_clock): otherwise a quiet
item's profit is divided by the few minutes in which it moved.

No-lookahead guarantee: every quote for bar t is derived only from bars
strictly before t. This is enforced by shifting the quote series by one bar and
is covered by a truncation-equivalence test — a backtest run on data truncated
at bar T produces identical trades to the full run restricted to bars <= T.

What this does NOT model:
    * queue position or being outbid by another flipper
    * the 8-slot Grand Exchange offer limit (handled at portfolio level)
    * player attention — it assumes you re-quote every bar
    * price impact of your own participation
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ge500.flip.fills import FillAssumptions, buy_fill_quantity, sell_fill_quantity
from ge500.flip.tax import EXEMPT_NAMES, NOT_RESELLABLE, ge_tax
from ge500.source_panels import TRANSITION, interval_panels

log = logging.getLogger(__name__)


@dataclass
class ItemResult:
    item_id: int
    name: str
    bars: int
    realised_gp: float = 0.0
    units_bought: float = 0.0
    units_sold: float = 0.0
    round_trips: int = 0
    winning_trips: int = 0
    tax_paid: float = 0.0
    peak_inventory_value: float = 0.0
    peak_units: float = 0.0
    end_units: float = 0.0
    end_inventory_cost: float = 0.0
    unrealised_gp: float = 0.0
    stopped_out: int = 0
    repriced: int = 0
    last_trip_equity: float = 0.0
    hold_bars_total: float = 0.0
    buy_limit: float = 0.0
    equity_curve: list[float] = field(default_factory=list)

    @property
    def hours(self) -> float:
        return self.bars * 5 / 60

    @property
    def total_gp(self) -> float:
        """Realised profit plus the mark-to-market of anything still held."""
        return self.realised_gp + self.unrealised_gp

    @property
    def gp_per_hour(self) -> float:
        """Scored on TOTAL profit, so an item that only looks good because its
        losses are sitting in unsold inventory cannot rank highly."""
        return self.total_gp / self.hours if self.hours else 0.0

    @property
    def capital_required(self) -> float:
        """Peak gold tied up in inventory — the honest capital number."""
        return self.peak_inventory_value

    @property
    def return_on_capital(self) -> float:
        return (self.total_gp / self.capital_required) if self.capital_required else 0.0

    @property
    def win_rate(self) -> float:
        return (self.winning_trips / self.round_trips) if self.round_trips else 0.0

    @property
    def avg_hold_bars(self) -> float:
        return (self.hold_bars_total / self.round_trips) if self.round_trips else 0.0

    def as_row(self) -> dict:
        return {
            "item_id": self.item_id, "name": self.name, "bars": self.bars,
            "hours": round(self.hours, 1),
            "realised_gp": round(self.realised_gp),
            "unrealised_gp": round(self.unrealised_gp),
            "total_gp": round(self.total_gp),
            "gp_per_hour": round(self.gp_per_hour),
            "capital_required": round(self.capital_required),
            "return_on_capital": round(self.return_on_capital, 4),
            "round_trips": self.round_trips, "win_rate": round(self.win_rate, 3),
            "units_bought": int(self.units_bought), "units_sold": int(self.units_sold),
            "tax_paid": round(self.tax_paid),
            "avg_hold_bars": round(self.avg_hold_bars, 1),
            "stopped_out": self.stopped_out,
            "repriced": self.repriced,
            "unsold_units": int(self.end_units),
            "unsold_cost": round(self.end_inventory_cost),
            "buy_limit": int(self.buy_limit),
        }


def backtest_item(bars: pd.DataFrame, item_id: int, name: str, buy_limit: float,
                  assumptions: FillAssumptions, exempt: bool = False,
                  capital: float = float("inf")) -> ItemResult:
    """Simulate market-making one item.

    `bars` must be sorted by interval_start with columns hi, lo, hv, lv.
    """
    hi = bars["hi"].to_numpy(dtype="float64")
    lo = bars["lo"].to_numpy(dtype="float64")
    hv = bars["hv"].to_numpy(dtype="float64")
    lv = bars["lv"].to_numpy(dtype="float64")
    n = len(bars)
    res = ItemResult(item_id=item_id, name=name, bars=n, buy_limit=buy_limit)
    if n < 3:
        return res

    # Quotes for bar t come from bars before t. Shifting here is what makes the
    # simulation causal; nothing below may read hi[t]/lo[t] for a decision.
    life = max(int(assumptions.offer_life_bars), 1)
    seen_lo = pd.Series(lo).ffill(limit=life).shift(1).to_numpy()
    quote_buy = np.ceil(seen_lo)
    quote_sell = np.floor(pd.Series(hi).ffill(limit=life).shift(1).to_numpy())
    # What a finished buy is offered at, however long ago that side last traded.
    any_ask = np.floor(pd.Series(hi).ffill().shift(1).to_numpy())
    dump_at = np.floor(seen_lo)

    # Trailing share of bars that had instant-buy flow, i.e. the flow our sell
    # leg needs. Computed with a cumulative sum over bars strictly before t, so
    # it carries no information from the bar being traded.
    had_exit_flow = (np.isfinite(hi) & (hv > 0)).astype("float64")
    cum = np.concatenate(([0.0], np.cumsum(had_exit_flow)))
    lb = assumptions.lookback_bars
    starts = np.maximum(0, np.arange(n) - lb)
    window_len = np.arange(n) - starts
    with np.errstate(invalid="ignore", divide="ignore"):
        exit_flow_share = np.where(window_len > 0,
                                   (cum[np.arange(n)] - cum[starts]) / window_len, 0.0)

    units = 0.0              # inventory held
    cost_basis = 0.0         # gold spent on current inventory
    bought_in_window: list[tuple[int, float]] = []   # (bar index, qty) for the limit
    equity = 0.0

    # Offer state machine. A Grand Exchange offer is placed once at a fixed
    # price and then fills gradually, bar after bar, until it completes or you
    # cancel it. Modelling a flip as a single-bar fill was wrong in a way that
    # mattered: it capped throughput at one bar of flow per round trip when the
    # real cap is the four-hour buy limit.
    state = "IDLE"           # IDLE -> BUYING -> SELLING -> IDLE
    offer_price = 0.0        # price of the live offer; fixed until cancelled
    offer_target = 0.0       # units the live offer still wants
    offer_placed = 0         # bar the live offer was placed
    trip_opened = 0          # bar the current round trip started
    trip_cost = 0.0          # gold spent acquiring the current position

    for t in range(1, n):
        bid, ask = quote_buy[t], quote_sell[t]
        quotes_ok = np.isfinite(bid) and np.isfinite(ask) and bid > 0 and ask > 0

        # --- IDLE: decide whether to open a flip ---------------------------
        if state == "IDLE" and quotes_ok:
            # Never open into a spread that cannot pay the tax.
            spread_ok = float(ge_tax(ask, exempt)) + bid < ask
            # Never buy what there is no recent evidence you can sell.
            can_exit = exit_flow_share[t] >= assumptions.min_exit_flow_share

            cutoff = t - assumptions.limit_window_bars
            bought_in_window = [(i, q) for i, q in bought_in_window if i > cutoff]
            room = max(0.0, buy_limit - sum(q for _i, q in bought_in_window))
            affordable = (np.floor(capital / bid) if np.isfinite(capital) else room)

            if spread_ok and can_exit and room > 0 and affordable > 0:
                state = "BUYING"
                offer_price = bid
                offer_target = float(min(room, affordable))
                offer_placed = t
                trip_opened = t
                trip_cost = 0.0

        # --- BUYING: the standing buy offer absorbs instant-sell flow ------
        if state == "BUYING":
            cutoff = t - assumptions.limit_window_bars
            bought_in_window = [(i, q) for i, q in bought_in_window if i > cutoff]
            room = max(0.0, buy_limit - sum(q for _i, q in bought_in_window))
            qty = buy_fill_quantity(offer_price, lo[t], lv[t], assumptions)
            qty = float(min(qty, offer_target, room))
            if qty > 0:
                units += qty
                cost_basis += qty * offer_price
                trip_cost += qty * offer_price
                offer_target -= qty
                bought_in_window.append((t, qty))
                res.units_bought += qty
                res.peak_inventory_value = max(res.peak_inventory_value, cost_basis)
                res.peak_units = max(res.peak_units, units)

            expired = (t - offer_placed) >= assumptions.offer_life_bars
            if offer_target <= 0 or expired or room <= 0:
                # Cancel whatever is unfilled and flip the slot to the sell side.
                if units > 0:
                    # Opening needed a benchmark for this side, so there is one.
                    state, offer_price, offer_target, offer_placed = "SELLING", any_ask[t], units, t
                else:
                    state = "IDLE"

        # --- SELLING: the standing sell offer absorbs instant-buy flow -----
        elif state == "SELLING":
            held = t - trip_opened
            dumping = held >= assumptions.max_hold_bars
            if held >= assumptions.min_hold_bars and not dumping:
                qty = sell_fill_quantity(offer_price, hi[t], hv[t], assumptions)
                qty = float(min(qty, units))
                if qty > 0:
                    avg_cost = cost_basis / units
                    tax = float(ge_tax(offer_price, exempt)) * qty
                    pnl = qty * offer_price - tax - qty * avg_cost
                    units -= qty
                    cost_basis -= qty * avg_cost
                    res.units_sold += qty
                    res.realised_gp += pnl
                    res.tax_paid += tax
                    equity += pnl

            if units <= 0:
                # Round trip closed. Score it on the whole trip, not per fill,
                # so win rate counts flips rather than partial fills.
                res.round_trips += 1
                res.hold_bars_total += held
                if equity > res.last_trip_equity:
                    res.winning_trips += 1
                res.last_trip_equity = equity
                state, units, cost_basis = "IDLE", 0.0, 0.0
            elif dumping and quotes_ok:
                # Time stop: give the offer up and sell into the instant-sell benchmark, bar after bar, as
                # fast as our share of that flow allows. Booking the loss frees the slot; an unsold position
                # is not a flat position, it is a loss you declined to book. But a stop doesn't make buyers
                # appear: stock nobody buys stays, and is marked to market at the end.
                flow = lv[t] if np.isfinite(lv[t]) else 0.0
                qty = float(min(units, np.floor(flow * assumptions.participation)))
                if qty > 0:
                    part = cost_basis * (qty / units)
                    tax = float(ge_tax(dump_at[t], exempt)) * qty
                    pnl = qty * dump_at[t] - tax - part
                    units -= qty
                    cost_basis -= part
                    res.realised_gp += pnl
                    res.tax_paid += tax
                    res.units_sold += qty
                    equity += pnl
                if units <= 0:
                    res.round_trips += 1
                    res.stopped_out += 1
                    res.hold_bars_total += held
                    if equity > res.last_trip_equity:
                        res.winning_trips += 1
                    res.last_trip_equity = equity
                    state, units, cost_basis = "IDLE", 0.0, 0.0
            elif (t - offer_placed) >= assumptions.offer_life_bars and quotes_ok:
                # Nobody took it at that price. Cancel and re-post at the market.
                offer_price, offer_placed = ask, t
                res.repriced += 1

        res.equity_curve.append(equity)

    res.end_units = units
    res.end_inventory_cost = cost_basis
    # Mark leftover stock to the last instant-sell benchmark, net of tax. Ignoring
    # it would flatter every result by hiding positions that never closed.
    if units > 0:
        last_bid = float(np.floor(lo[np.isfinite(lo)][-1])) if np.isfinite(lo).any() else 0.0
        liquidation = units * (last_bid - float(ge_tax(last_bid, exempt)))
        res.unrealised_gp = liquidation - cost_basis
    return res


def load_bars(conn, hours: int = 168, min_bars: int | None = None) -> pd.DataFrame:
    """5-minute bars for every item with enough history to simulate: 200 of them, or half of a shorter window."""
    min_bars = min(200, hours * 12 // 2) if min_bars is None else min_bars
    df = pd.read_sql(
        """SELECT o.item_id, o.interval_start, o.avg_high_price AS hi,
                  o.avg_low_price AS lo, o.high_price_volume AS hv,
                  o.low_price_volume AS lv, i.name, i.buy_limit
           FROM price_observations_5m o
           JOIN items i USING (item_id)
           WHERE o.interval_start > now() - (%(h)s || ' hours')::interval
           ORDER BY o.item_id, o.interval_start""",
        conn, params={"h": hours})
    for col in ("hi", "lo", "hv", "lv", "buy_limit"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = current_panel_only(df)
    return busy_enough(df[df["buy_limit"].notna() & (df["buy_limit"] > 0)
                          & ~df["name"].isin(NOT_RESELLABLE)], min_bars)


def busy_enough(bars: pd.DataFrame, min_bars: int) -> pd.DataFrame:
    """The bars of items that have at least `min_bars` of them."""
    return bars[bars.groupby("item_id")["item_id"].transform("size") >= min_bars]


def on_the_clock(bars: pd.DataFrame, first=None, last=None) -> pd.DataFrame:
    """One item's bars with a row for every five minutes from `first` to `last`.

    The feed has no row for an interval in which an item did not trade. Those
    become bars without prices and without volume.
    """
    at = pd.to_datetime(bars["interval_start"], utc=True)
    grid = pd.date_range(at.min() if first is None else first,
                         at.max() if last is None else last, freq="5min", name="interval_start")
    out = bars.assign(interval_start=at).set_index("interval_start")[["hi", "lo", "hv", "lv"]]
    out = out.reindex(grid)
    out[["hv", "lv"]] = out[["hv", "lv"]].fillna(0.0)
    return out.reset_index()


def run_items(bars: pd.DataFrame, assumptions: FillAssumptions,
              capital: float = float("inf")) -> pd.DataFrame:
    """Backtest every item in `bars` over the same stretch of clock time."""
    if bars.empty:
        return pd.DataFrame()
    at = pd.to_datetime(bars["interval_start"], utc=True)
    first, last = at.min(), at.max()
    rows = []
    for item_id, group in bars.groupby("item_id", sort=False):
        name = str(group["name"].iloc[0])
        res = backtest_item(
            on_the_clock(group, first, last), int(item_id), name,
            float(group["buy_limit"].iloc[0]), assumptions,
            exempt=name in EXEMPT_NAMES, capital=capital)
        if res.round_trips or res.units_bought:
            rows.append(res.as_row())
    return pd.DataFrame(rows)


def current_panel_only(df: pd.DataFrame, length: pd.Timedelta = pd.Timedelta(minutes=5)) -> pd.DataFrame:
    """Fill capacity is a share of observed volume, and observed volume changed
    meaning at the 2026-09-30 source switch (ge500/source_panels.py). A window
    that spans it would pick on one population of trades and score on another,
    so keep only bars from the newest panel present."""
    if df.empty:
        return df
    panels = interval_panels(df["interval_start"], length)
    present = [p for p in dict.fromkeys(panels[np.argsort(df["interval_start"].to_numpy())])
               if p != TRANSITION]
    if not present:
        return df.iloc[0:0]
    newest = present[-1]
    keep = panels == newest
    if not keep.all():
        log.warning("window spans a source-panel change: using only the %d of %d bars "
                    "from the %r panel", int(keep.sum()), len(df), newest)
    return df[keep]


def run(conn, hours: int = 168, assumptions: FillAssumptions | None = None,
        capital_per_item: float = float("inf"),
        item_ids: list[int] | None = None) -> pd.DataFrame:
    """Backtest every eligible item. Returns one row per item."""
    assumptions = assumptions or FillAssumptions()
    bars = load_bars(conn, hours=hours)
    if item_ids:
        bars = bars[bars["item_id"].isin(item_ids)]
    if bars.empty:
        log.warning("no 5-minute bars available for the requested window")
        return pd.DataFrame()

    log.info("backtesting %d items over %d bars (%s)",
             bars["item_id"].nunique(),
             int(bars.groupby("item_id").size().median()), assumptions.describe())

    out = run_items(bars, assumptions, capital_per_item)
    if out.empty:
        return out
    return out.sort_values("gp_per_hour", ascending=False).reset_index(drop=True)
