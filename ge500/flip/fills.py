"""The fill model — the single most important assumption in this project.

We never observe the order book, so we cannot know whether a specific offer
would have filled. What we DO observe, per 5-minute bar per item, is:

    avg_high_price   average price of INSTANT-BUY transactions in the bar
    high_price_volume  units bought instantly
    avg_low_price    average price of INSTANT-SELL transactions in the bar
    low_price_volume   units sold instantly

A flipper is on the other side of those trades. When somebody instant-sells,
they are hitting a standing buy offer — possibly ours. So:

    A BUY offer at price P is assumed to fill in bar t if somebody instant-sold
    in that bar (low_price_volume > 0) at an average price at or below P.

    A SELL offer at price Q is assumed to fill in bar t if somebody instant-bought
    (high_price_volume > 0) at an average price at or above Q.

Quantity is capped three ways, deliberately pessimistic:

    1. participation — we can only be a fraction of the flow, because other
       flippers are quoting too. Default 10%.
    2. buy limit — the game's per-item 4-hour cap.
    3. capital / inventory — you cannot buy what you cannot afford or sell what
       you do not hold.

Known ways this model is OPTIMISTIC, all of which inflate results:
    * using the bar AVERAGE means half the trades in the bar happened at worse
      prices than our benchmark;
    * it ignores queue position — being first in line at a price matters;
    * it assumes our offer was already standing when the flow arrived.

Known ways it is PESSIMISTIC:
    * 10% participation is low for a thin item you would dominate;
    * it refuses partial-bar fills at prices better than the average.

Because the optimistic errors are the dangerous ones, `participation` should be
treated as the main safety dial and results quoted with it stated.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

DEFAULT_PARTICIPATION = 0.10
BUY_LIMIT_WINDOW_BARS = 48        # 4 hours of 5-minute bars


@dataclass(frozen=True)
class FillAssumptions:
    """Every lever that makes a backtest more or less believable, in one place."""

    participation: float = DEFAULT_PARTICIPATION
    # Require the bar's benchmark price to be at least this fraction better than
    # our quote before we claim a fill (0 = fill at exactly the benchmark).
    price_buffer: float = 0.0
    # A round trip may not open and close inside the same bar.
    min_hold_bars: int = 1
    # Cancel and re-quote if an offer has not filled within this many bars.
    offer_life_bars: int = 12       # one hour
    limit_window_bars: int = BUY_LIMIT_WINDOW_BARS

    # --- exit-liquidity gate -------------------------------------------------
    # Do not open a position in an item that has not recently shown the flow you
    # need to close it. Measured over the trailing `lookback_bars` only, so the
    # decision at bar t uses nothing from bar t onward.
    lookback_bars: int = 36                 # three hours
    min_exit_flow_share: float = 0.50       # share of trailing bars with instant-buy flow

    # Time stop. Holding an unsold position forever is not a strategy, it is a
    # loss you have declined to book. Real flippers cut and move the slot on.
    max_hold_bars: int = 48                 # four hours

    def describe(self) -> str:
        return (f"participation {self.participation:.0%} of observed flow, "
                f"price buffer {self.price_buffer:.2%}, "
                f"minimum hold {self.min_hold_bars} bar(s), "
                f"exit-flow gate {self.min_exit_flow_share:.0%} of "
                f"{self.lookback_bars} trailing bars, "
                f"time stop {self.max_hold_bars} bars, "
                f"buy-limit window {self.limit_window_bars} bars")


def buy_fill_quantity(offer_price, bar_low_price, bar_low_volume,
                      assumptions: FillAssumptions):
    """Units our BUY offer absorbs in one bar.

    Fills when instant-sell flow existed at or below our price.
    """
    price = np.asarray(offer_price, dtype="float64")
    bench = np.asarray(bar_low_price, dtype="float64")
    vol = np.asarray(bar_low_volume, dtype="float64")
    threshold = price * (1.0 - assumptions.price_buffer)
    hit = np.isfinite(bench) & (vol > 0) & (bench <= threshold)
    qty = np.where(hit, np.floor(vol * assumptions.participation), 0.0)
    return qty if qty.ndim else float(qty)


def sell_fill_quantity(offer_price, bar_high_price, bar_high_volume,
                       assumptions: FillAssumptions):
    """Units our SELL offer unloads in one bar.

    Fills when instant-buy flow existed at or above our price.
    """
    price = np.asarray(offer_price, dtype="float64")
    bench = np.asarray(bar_high_price, dtype="float64")
    vol = np.asarray(bar_high_volume, dtype="float64")
    threshold = price * (1.0 + assumptions.price_buffer)
    hit = np.isfinite(bench) & (vol > 0) & (bench >= threshold)
    qty = np.where(hit, np.floor(vol * assumptions.participation), 0.0)
    return qty if qty.ndim else float(qty)


def two_sided_share(bar_high_price, bar_low_price,
                    bar_high_volume, bar_low_volume) -> float:
    """Fraction of bars where both sides traded.

    An item that is rarely two-sided cannot be market-made: you will fill one
    leg and be left holding inventory.
    """
    hi = np.asarray(bar_high_price, dtype="float64")
    lo = np.asarray(bar_low_price, dtype="float64")
    hv = np.asarray(bar_high_volume, dtype="float64")
    lv = np.asarray(bar_low_volume, dtype="float64")
    if hi.size == 0:
        return 0.0
    both = np.isfinite(hi) & np.isfinite(lo) & (hv > 0) & (lv > 0)
    return float(both.mean())
