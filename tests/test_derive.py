"""Derivation correctness: blended price formula, calendar-lag returns,
trailing-only windows, determinism."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from ge500.analytics.derive_daily import blended_price, compute_stats, quality


def obs_frame(rows):
    return pd.DataFrame(rows, columns=[
        "item_id", "date", "avg_high_price", "avg_low_price",
        "high_price_volume", "low_price_volume", "provenance"])


def test_blended_price_both_sides_volume_weighted():
    df = obs_frame([(1, date(2026, 1, 1), 110.0, 100.0, 300, 100, "observed")])
    # (110*300 + 100*100) / 400 = 107.5
    assert blended_price(df).iloc[0] == pytest.approx(107.5)


def test_blended_price_single_side_and_zero_volume():
    df = obs_frame([
        (1, date(2026, 1, 1), 110.0, None, 300, 0, "observed"),    # one side
        (2, date(2026, 1, 1), None, 95.0, 0, 50, "observed"),
        (3, date(2026, 1, 1), 120.0, 100.0, 0, 0, "observed"),     # zero volume
    ])
    out = blended_price(df)
    assert out.iloc[0] == pytest.approx(110.0)
    assert out.iloc[1] == pytest.approx(95.0)
    assert out.iloc[2] == pytest.approx(110.0)  # plain mean fallback


def test_quality_labels():
    df = obs_frame([
        (1, date(2026, 1, 1), 110.0, 100.0, 1, 1, "observed"),
        (2, date(2026, 1, 1), 110.0, None, 1, 0, "observed"),
        (3, date(2026, 1, 1), None, None, 0, 0, "observed"),
    ])
    assert list(quality(df)) == ["two_sided", "one_sided", "zero_volume"]


def base_series(prices: dict[date, float], item_id=1):
    return obs_frame([
        (item_id, d, p, p, 10, 10, "observed") for d, p in prices.items()
    ])


def test_return_1d_exact_calendar_lag_and_gap_null():
    d0 = date(2026, 1, 1)
    obs = base_series({d0: 100.0, d0 + timedelta(days=1): 110.0,
                       d0 + timedelta(days=3): 121.0})  # gap on day 2
    stats = compute_stats(obs).set_index("date")
    assert stats.loc[d0 + timedelta(days=1), "return_1d"] == pytest.approx(0.10)
    # day 3 has no day-2 price -> exact-lag return must be NULL, not vs day 1
    assert np.isnan(stats.loc[d0 + timedelta(days=3), "return_1d"])


def test_return_7d_and_30d():
    d0 = date(2026, 1, 1)
    prices = {d0 + timedelta(days=i): 100.0 * (1.01 ** i) for i in range(40)}
    stats = compute_stats(base_series(prices)).set_index("date")
    t = d0 + timedelta(days=35)
    assert stats.loc[t, "return_7d"] == pytest.approx(1.01 ** 7 - 1)
    assert stats.loc[t, "return_30d"] == pytest.approx(1.01 ** 30 - 1)


def test_trailing_windows_have_no_lookahead():
    """Changing the future must not change any stat dated T (truncation test)."""
    d0 = date(2026, 1, 1)
    prices = {d0 + timedelta(days=i): 100.0 + i for i in range(60)}
    full = compute_stats(base_series(prices))
    cut = d0 + timedelta(days=40)
    trunc = compute_stats(base_series({d: p for d, p in prices.items() if d <= cut}))
    f = full[full["date"] <= cut].reset_index(drop=True)
    t = trunc.reset_index(drop=True)
    pd.testing.assert_frame_equal(f, t)


def test_high_low_30d_trailing():
    d0 = date(2026, 1, 1)
    prices = {d0 + timedelta(days=i): float(100 + (i if i < 10 else 20 - i)) for i in range(45)}
    stats = compute_stats(base_series(prices)).set_index("date")
    t = d0 + timedelta(days=44)
    window = [prices[d0 + timedelta(days=i)] for i in range(15, 45)]
    assert stats.loc[t, "high_30d"] == pytest.approx(max(window))
    assert stats.loc[t, "low_30d"] == pytest.approx(min(window))


def test_traded_value_and_volumes():
    df = obs_frame([(1, date(2026, 1, 1), 110.0, 100.0, 300, 100, "observed")])
    stats = compute_stats(df)
    assert stats["traded_value"].iloc[0] == pytest.approx(110 * 300 + 100 * 100)
    assert stats["total_volume"].iloc[0] == 400
    assert stats["source_provenance"].iloc[0] == "observed"


def test_deterministic():
    d0 = date(2026, 1, 1)
    prices = {d0 + timedelta(days=i): 100.0 + (i * 7 % 13) for i in range(50)}
    a = compute_stats(base_series(prices))
    b = compute_stats(base_series(prices))
    pd.testing.assert_frame_equal(a, b)
