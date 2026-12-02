"""Grand Exchange market-making research.

This package treats flipping as what it actually is: providing liquidity and
earning the spread, subject to a per-item inventory cap (the buy limit), a
transaction tax, and uncertain fills.

It is decision support. It reads public price data and tells a human which
offers to place. It does not touch the game, automate a client, or interact
with an account in any way.

The central claim it makes, and the reason it exists: an instantaneous quoted
margin is not a tradeable margin. Everything here is built to separate the two.
"""

from ge500.flip.tax import ge_tax, net_margin  # noqa: F401
