from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from ge500.analytics.breadth import compute_breadth
from ge500.analytics.sector_index import sector_breadth


def stats_frame(day_prices: dict[int, list[float | None]], start=date(2026, 1, 1)):
    """day_prices: item -> list of daily prices (None = no trade that day)."""
    rows = []
    for item, series in day_prices.items():
        hist: list[float] = []
        for i, p in enumerate(series):
            if p is None:
                continue
            hist.append(p)
            window = hist[-30:]
            rows.append({
                "item_id": item, "date": start + timedelta(days=i),
                "representative_price": p,
                "traded_value": 1e7, "total_volume": 100,
                "return_1d": None, "volatility_30d": None,
                "moving_average_7d": float(np.mean(window[-7:])),
                "moving_average_30d": float(np.mean(window)),
                "high_30d": max(window), "low_30d": min(window),
                "observation_count": len(window), "source_quality": "two_sided",
            })
    return pd.DataFrame(rows)


def test_up_down_unchanged_fractions():
    stats = stats_frame({
        1: [100, 110],   # up
        2: [100, 90],    # down
        3: [100, 100],   # unchanged
        4: [100, 105],   # up
    })
    b = compute_breadth(stats, min_comparable=1)
    day2 = b.iloc[-1]
    assert day2["n_comparable"] == 4
    assert day2["pct_up"] == pytest.approx(0.5)
    assert day2["pct_down"] == pytest.approx(0.25)
    assert day2["pct_unchanged"] == pytest.approx(0.25)
    assert day2["advance_decline_ratio"] == pytest.approx(2.0)


def test_gap_days_not_counted_as_comparable():
    stats = stats_frame({
        1: [100, None, 120],  # gap: day3 has no day2 price -> not comparable
        2: [100, 101, 102],
    })
    b = compute_breadth(stats, min_comparable=1)
    last = b.iloc[-1]
    assert last["n_comparable"] == 1
    assert last["pct_up"] == pytest.approx(1.0)


def test_new_highs_and_lows():
    up = list(range(100, 140))          # sets a new 30d high every day
    flat = [100] * 40
    stats = stats_frame({1: [float(x) for x in up], 2: [float(x) for x in flat]})
    b = compute_breadth(stats, min_comparable=1)
    assert b.iloc[-1]["new_30d_highs"] == 1
    assert b.iloc[-1]["new_30d_lows"] == 0


def test_breadth_score_bounds():
    stats = stats_frame({1: [100, 110, 120], 2: [100, 90, 80]})
    b = compute_breadth(stats, min_comparable=1)
    assert ((b["breadth_score"] >= 0) & (b["breadth_score"] <= 100)).all()


def test_thin_cross_sections_are_dropped_not_reported():
    """A '% advancing' across a handful of items is noise; the default guard
    must remove those days entirely rather than publish a misleading number."""
    stats = stats_frame({1: [100, 110], 2: [100, 90]})
    assert compute_breadth(stats).empty            # 2 items < MIN_COMPARABLE
    assert not compute_breadth(stats, min_comparable=1).empty


def test_breadth_counts_the_basket_of_the_day():
    """Item 3 leaves the index on day 3, item 4 joins it. Neither votes on a day it was not in."""
    stats = stats_frame({1: [100, 110, 121, 133], 2: [100, 110, 121, 133],
                         3: [100, 90, 80, 70], 4: [100, 90, 80, 70]})
    days = pd.date_range("2026-01-01", periods=4, freq="D")
    weights = pd.DataFrame({1: 0.4, 2: 0.4, 3: [0.2, 0.2, np.nan, np.nan], 4: [np.nan, np.nan, 0.0, 0.2]}, index=days)
    b = compute_breadth(stats, {1, 2, 3, 4}, min_comparable=1, members=weights)
    assert b["n_comparable"].tolist() == [3, 2, 3]
    assert b["pct_up"].tolist() == pytest.approx([2 / 3, 1.0, 2 / 3])
    assert b["new_30d_lows"].tolist() == [1, 0, 1]
    # without the baskets every item votes every day
    assert compute_breadth(stats, {1, 2, 3, 4}, min_comparable=1)["n_comparable"].tolist() == [4, 4, 4]


def test_sector_breadth_counts_the_basket_of_the_day():
    up, down = [100 * 1.1 ** i for i in range(3)], [100 * 0.9 ** i for i in range(3)]
    stats = stats_frame({**{i: up for i in range(20)}, **{i: down for i in range(20, 40)}})
    sectors = pd.DataFrame({"item_id": range(40), "sector": "Runes"})
    days = pd.date_range("2026-01-01", periods=3, freq="D")
    weights = pd.DataFrame({i: ([0.05] * 3 if i < 20 else [0.05, 0.05, 0.0]) for i in range(40)}, index=days)
    b = sector_breadth(stats, sectors, set(range(40)), members=weights).sort_values("date")
    assert b["n_comparable"].tolist() == [40, 20]
    assert b["pct_up"].tolist() == [0.5, 1.0]
