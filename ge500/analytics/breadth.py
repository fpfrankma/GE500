"""Daily market breadth over the eligible universe.

Breadth answers "did the whole economy move, or one big item?" — all measures
are equal-voice across items, independent of size. Eligible items per day are
those with a price today and a comparable price exactly one calendar day prior
(so gaps don't fake 'unchanged').

Composite breadth score (0-100), reported alongside its components, never
instead of them:  0.5 * %advancing + 0.5 * %above 30d MA.
Rationale: one fast component (today's direction) and one slow component
(position vs trend), both bounded and interpretable. Kept deliberately simple.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

UNCHANGED_EPS = 1e-6  # relative move below this counts as unchanged
# A "percentage of items advancing" computed across a handful of items is noise,
# not breadth. Days with a thinner cross-section than this are not reported at
# all rather than reported with a misleading percentage.
MIN_COMPARABLE = 50


def in_basket(weights: pd.DataFrame, like: pd.DataFrame) -> pd.DataFrame:
    """Which items were in the index on which day, in the shape of `like`."""
    return weights.reindex(index=like.index, columns=like.columns).fillna(0.0) > 0


def compute_breadth(stats: pd.DataFrame, eligible_items: set[int] | None = None,
                    min_comparable: int = MIN_COMPARABLE,
                    members: pd.DataFrame | None = None) -> pd.DataFrame:
    """Breadth per day. `members` (index weights, dates by items) limits each day to the items in that day's basket."""
    df = stats if eligible_items is None else stats[stats["item_id"].isin(eligible_items)]

    price = df.pivot(index="date", columns="item_id", values="representative_price")
    price.index = pd.to_datetime(price.index)
    price = price.reindex(pd.date_range(price.index.min(), price.index.max(), freq="D"))
    ma7 = df.pivot(index="date", columns="item_id", values="moving_average_7d")
    ma30 = df.pivot(index="date", columns="item_id", values="moving_average_30d")
    for m in (ma7, ma30):
        m.index = pd.to_datetime(m.index)
    ma7 = ma7.reindex(price.index)
    ma30 = ma30.reindex(price.index)
    high30 = df.pivot(index="date", columns="item_id", values="high_30d")
    low30 = df.pivot(index="date", columns="item_id", values="low_30d")
    for m in (high30, low30):
        m.index = pd.to_datetime(m.index)
    high30 = high30.reindex(price.index)
    low30 = low30.reindex(price.index)

    ret = price / price.shift(1) - 1.0                       # exact 1-day comparisons only
    if members is not None:
        inside = in_basket(members, price)
        ret, price, ma7, ma30 = (x.where(inside) for x in (ret, price, ma7, ma30))
    comparable = ret.notna()
    n = comparable.sum(axis=1)

    up = (ret > UNCHANGED_EPS).sum(axis=1)
    down = (ret < -UNCHANGED_EPS).sum(axis=1)
    unchanged = comparable.sum(axis=1) - up - down

    above7 = ((price > ma7) & ma7.notna()).sum(axis=1) / ma7.notna().sum(axis=1)
    above30 = ((price > ma30) & ma30.notna()).sum(axis=1) / ma30.notna().sum(axis=1)

    # New 30d high: today's price equals the trailing 30d max AND exceeds the
    # trailing max as of yesterday (i.e. the record was actually set today).
    new_high = ((price >= high30) & (price > high30.shift(1))).sum(axis=1)
    new_low = ((price <= low30) & (price < low30.shift(1))).sum(axis=1)

    out = pd.DataFrame({
        "n_comparable": n,
        "pct_up": up / n,
        "pct_down": down / n,
        "pct_unchanged": unchanged / n,
        "advance_decline_ratio": up / down.replace(0, np.nan),
        "pct_above_ma7": above7,
        "pct_above_ma30": above30,
        "new_30d_highs": new_high,
        "new_30d_lows": new_low,
    })
    out["breadth_score"] = 100 * (0.5 * out["pct_up"] + 0.5 * out["pct_above_ma30"])
    return out[out["n_comparable"] >= min_comparable]
