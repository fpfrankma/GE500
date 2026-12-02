"""Grand Exchange tax.

Verified against the OSRS Wiki update page for "Grand Exchange Tax & Item Sink"
(9 December 2021):

  * 1% of the sale price, charged to the SELLER
  * no tax on items selling below 100 gp
  * capped at 5,000,000 gp, which binds from a 500,000,000 gp sale price upward
  * a short exemption list (starter tools) plus Bonds

Getting this wrong quietly destroys a strategy's economics, so it lives alone in
one small module with its own tests.
"""

from __future__ import annotations

import numpy as np

TAX_RATE = 0.01
TAX_FREE_BELOW = 100
TAX_CAP = 5_000_000

# Items the game does not tax. Names are matched exactly against the mapping.
EXEMPT_NAMES = frozenset({
    "Old school bond",
    "Chisel", "Gardening trowel", "Glassblowing pipe", "Hammer", "Needle",
    "Pestle and mortar", "Rake", "Saw", "Secateurs", "Seed dibber", "Shears",
    "Spade", "Watering can",
})


def ge_tax(sale_price, exempt=False):
    """Tax paid by the seller on a unit sold at `sale_price`.

    Accepts scalars or arrays. The game floors the 1% before applying the cap.
    """
    price = np.asarray(sale_price, dtype="float64")
    tax = np.floor(price * TAX_RATE)
    tax = np.where(price < TAX_FREE_BELOW, 0.0, tax)
    tax = np.minimum(tax, TAX_CAP)
    tax = np.where(np.asarray(exempt, dtype=bool), 0.0, tax)
    return tax if tax.ndim else float(tax)


def net_margin(buy_price, sell_price, exempt=False):
    """Profit per unit after tax. Negative means the round trip loses money."""
    buy = np.asarray(buy_price, dtype="float64")
    sell = np.asarray(sell_price, dtype="float64")
    margin = sell - buy - ge_tax(sell, exempt)
    return margin if margin.ndim else float(margin)


def effective_tax_rate(sale_price, exempt=False):
    """Tax as a share of the sale price. Falls below 1% above the cap, which is
    a genuine (small) edge for very expensive items."""
    price = np.asarray(sale_price, dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        rate = np.where(price > 0, ge_tax(price, exempt) / price, 0.0)
    return rate if rate.ndim else float(rate)


def breakeven_sell(buy_price, exempt=False):
    """Lowest sale price that does not lose money on a unit bought at `buy_price`.

    Solves sell - buy - floor(0.01*sell) = 0. Below the cap that is
    approximately buy/0.99; the closed form is refined by one integer step.
    """
    buy = np.asarray(buy_price, dtype="float64")
    guess = np.where(np.asarray(exempt, dtype=bool), buy, np.ceil(buy / (1 - TAX_RATE)))
    # step up until the margin is genuinely non-negative (handles flooring)
    for _ in range(3):
        guess = np.where(net_margin(buy, guess, exempt) < 0, guess + 1, guess)
    return guess if guess.ndim else float(guess)
