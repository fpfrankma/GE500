"""Grand Exchange tax.

Checked against the OSRS Wiki (Grand Exchange, "Convenience fee and item sink"):

  * charged to the SELLER, as a share of the sale price, rounded down
  * 1% from 9 December 2021, 2% from 29 May 2025
  * so nothing below 100 gp at first, and nothing below 50 gp now
  * capped at 5,000,000 gp per item: at 2% that binds from 250,000,000 gp upward
  * a short exemption list (starter tools) plus Bonds

Anything that simulates past sales must say when they happened (`when`);
without it the current rate applies.

Getting this wrong quietly destroys a strategy's economics, so it lives alone in
one small module with its own tests.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TAX_FROM = pd.Timestamp("2021-12-09")
TWO_PERCENT_FROM = pd.Timestamp("2025-05-29")
TAX_RATE = 0.02                # today
TAX_CAP = 5_000_000

# Items the game does not tax. Names are matched exactly against the mapping.
EXEMPT_NAMES = frozenset({
    "Old school bond",
    "Chisel", "Gardening trowel", "Glassblowing pipe", "Hammer", "Needle",
    "Pestle and mortar", "Rake", "Saw", "Secateurs", "Seed dibber", "Shears",
    "Spade", "Watering can",
})

# No sales tax, but a bond bought on the Exchange cannot be sold again until its
# owner has paid 10% of its value to make it tradeable. It is not a flip.
NOT_RESELLABLE = frozenset({"Old school bond"})


def _coins_per_coin_of_tax(when):
    """50 at 2%, 100 at 1%, infinite before there was a tax."""
    if when is None:
        return 50.0
    day = pd.to_datetime(np.asarray(when), utc=True).tz_localize(None) if np.ndim(when) \
        else pd.Timestamp(when).tz_localize(None)
    return np.where(day >= TWO_PERCENT_FROM, 50.0, np.where(day >= TAX_FROM, 100.0, np.inf))


def ge_tax(sale_price, exempt=False, when=None):
    """Tax paid by the seller on a unit sold at `sale_price`.

    Accepts scalars or arrays. The game rounds down before applying the cap.
    Dividing by 50 is exact where multiplying by 0.02 is not.
    """
    price = np.asarray(sale_price, dtype="float64")
    tax = np.minimum(np.floor(price / _coins_per_coin_of_tax(when)), TAX_CAP)
    tax = np.where(np.asarray(exempt, dtype=bool), 0.0, tax)
    return tax if tax.ndim else float(tax)


def net_margin(buy_price, sell_price, exempt=False):
    """Profit per unit after tax. Negative means the round trip loses money."""
    buy = np.asarray(buy_price, dtype="float64")
    sell = np.asarray(sell_price, dtype="float64")
    margin = sell - buy - ge_tax(sell, exempt)
    return margin if margin.ndim else float(margin)


def effective_tax_rate(sale_price, exempt=False):
    """Tax as a share of the sale price. Falls below 2% above the cap, which is
    a genuine (small) edge for very expensive items."""
    price = np.asarray(sale_price, dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        rate = np.where(price > 0, ge_tax(price, exempt) / price, 0.0)
    return rate if rate.ndim else float(rate)


def breakeven_sell(buy_price, exempt=False):
    """Lowest sale price that does not lose money on a unit bought at `buy_price`.

    Solves sell - buy - tax(sell) = 0. Below the cap that is approximately
    buy/0.98; the closed form is refined by integer steps. Above it the tax no
    longer grows, so the answer is buy plus the cap.
    """
    buy = np.asarray(buy_price, dtype="float64")
    guess = np.where(np.asarray(exempt, dtype=bool), buy, np.maximum(buy, np.floor(np.minimum(buy / (1 - TAX_RATE), buy + TAX_CAP)) - 1))
    # step up until the margin is genuinely non-negative (handles flooring)
    for _ in range(4):
        guess = np.where(net_margin(buy, guess, exempt) < 0, guess + 1, guess)
    return guess if guess.ndim else float(guess)
