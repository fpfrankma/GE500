"""Anomaly classification and index valuation policies."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ge500.analytics import anomaly
from ge500.analytics.anomaly import (
    POLICIES, USES_FUTURE_INFO, classify, find_large_moves, policy_circuit_breaker,
    policy_freeze, policy_raw, policy_winsorize,
)

IDX = pd.date_range("2025-01-01", periods=12, freq="D")


def frame(series: dict[int, list]) -> pd.DataFrame:
    return pd.DataFrame(series, index=IDX, dtype=float)


# ---- circuit breaker -------------------------------------------------------------

def test_circuit_breaker_limits_a_single_day_move():
    px = frame({1: [100] * 5 + [1000] * 7})   # +900% overnight
    out = policy_circuit_breaker(px, limit=0.5)
    day_moves = out[1].pct_change().dropna()
    assert day_moves.max() <= 0.5 + 1e-9


def test_circuit_breaker_admits_a_persistent_repricing_in_full():
    px = frame({1: [100] * 3 + [300] * 9})    # genuine 3x repricing that holds
    out = policy_circuit_breaker(px, limit=0.5)
    assert out[1].iloc[-1] == pytest.approx(300.0, rel=1e-6)


def test_circuit_breaker_never_fully_admits_a_one_day_spike():
    px = frame({1: [100] * 5 + [1000] + [100] * 6})
    out = policy_circuit_breaker(px, limit=0.5)
    assert out[1].max() <= 150.0 + 1e-9          # only one 50% step got through
    assert out[1].iloc[-1] == pytest.approx(100.0, rel=1e-6)  # and it unwinds


def test_circuit_breaker_seeds_items_that_start_late():
    """Regression: a column beginning with NaN must seed from its first real
    price instead of staying NaN forever."""
    px = frame({1: [np.nan] * 4 + [100, 105, 110, 115, 120, 125, 130, 135]})
    out = policy_circuit_breaker(px, limit=0.5)
    assert out[1].iloc[:4].isna().all()
    assert out[1].iloc[4] == pytest.approx(100.0)
    assert out[1].iloc[5:].notna().all()


def test_circuit_breaker_uses_no_future_information():
    """Truncating the input cannot change already-computed values."""
    px = frame({1: [100, 120, 500, 130, 140, 150, 160, 170, 180, 190, 200, 210]})
    full = policy_circuit_breaker(px, limit=0.5)
    trunc = policy_circuit_breaker(px.iloc[:6], limit=0.5)
    pd.testing.assert_series_equal(full[1].iloc[:6], trunc[1], check_names=False)


def test_all_policies_leave_a_normal_series_untouched():
    px = frame({1: [100, 102, 101, 103, 105, 104, 106, 108, 107, 109, 111, 110]})
    for name, fn in POLICIES.items():
        out = fn(px, limit=0.5, volume=None)
        assert np.allclose(out[1].to_numpy(), px[1].to_numpy(), rtol=1e-9), name


def test_freeze_holds_through_a_spike():
    px = frame({1: [100] * 5 + [1000] + [100] * 6})
    out = policy_freeze(px, limit=0.5)
    assert out[1].max() == pytest.approx(100.0)


def test_winsorize_permanently_loses_a_genuine_repricing():
    """The measured weakness of policy B: the level never catches up."""
    px = frame({1: [100] * 3 + [300] * 9})
    out = policy_winsorize(px, limit=0.5)
    assert out[1].iloc[-1] == pytest.approx(150.0, rel=1e-6)
    assert out[1].iloc[-1] < px[1].iloc[-1]


def test_raw_policy_is_identity_after_ffill():
    px = frame({1: [100, np.nan, 120, 130, 140, 150, 160, 170, 180, 190, 200, 210]})
    pd.testing.assert_series_equal(policy_raw(px)[1], px[1].ffill(), check_names=False)


def test_future_info_policies_are_declared():
    assert USES_FUTURE_INFO == {"E_confirmed"}
    assert USES_FUTURE_INFO <= set(POLICIES)


def test_policies_never_modify_the_input():
    px = frame({1: [100] * 5 + [1000] + [100] * 6})
    before = px.copy()
    for fn in POLICIES.values():
        fn(px, limit=0.5, volume=None)
    pd.testing.assert_frame_equal(px, before)


# ---- classifier ------------------------------------------------------------------

def _cand(**kw):
    base = {"volume_ratio": 2.0, "one_sided": False, "total_volume": 1000,
            "reverted": False, "persisted": True, "moved_with_sector": False,
            "return_1d": 0.8, "sector_median_move": 0.0}
    base.update(kw)
    return pd.DataFrame([base])


def test_classify_thin_print():
    assert classify(_cand(volume_ratio=0.1, one_sided=True)).iloc[0] == "thin_print"
    assert classify(_cand(volume_ratio=0.2, total_volume=3)).iloc[0] == "thin_print"


def test_classify_transient_spike():
    assert classify(_cand(reverted=True, persisted=False)).iloc[0] == "transient_spike"


def test_classify_confirmed_and_sector_repricing():
    assert classify(_cand()).iloc[0] == "confirmed_repricing"
    assert classify(_cand(moved_with_sector=True)).iloc[0] == "sector_repricing"


def test_classify_persisted_low_volume():
    assert classify(_cand(volume_ratio=0.5)).iloc[0] == "persisted_low_volume"


def test_classify_labels_are_exhaustive():
    out = classify(pd.concat([_cand(), _cand(reverted=True, persisted=False),
                              _cand(volume_ratio=0.0, one_sided=True),
                              _cand(persisted=False)], ignore_index=True))
    assert out.notna().all()
    assert set(out) <= {"thin_print", "transient_spike", "sector_repricing",
                        "confirmed_repricing", "persisted_low_volume", "unclassified"}


def test_find_large_moves_ignores_illiquid_items_and_moves_across_a_gap():
    dates = pd.date_range("2025-01-01", periods=40, freq="D")
    rows = []
    for i, d in enumerate(dates):
        px = 100.0 if i < 30 else 300.0          # +200% on day 30
        rows.append({"item_id": 1, "date": d, "representative_price": px,
                     "traded_value": 5_000_000.0, "total_volume": 100,
                     "return_1d": 2.0 if i == 30 else 0.0,
                     "source_quality": "two_sided"})
    stats = pd.DataFrame(rows)
    sectors = pd.DataFrame({"item_id": [1], "sector": ["Melee Equipment"]})
    # 5M gp/day is below the 10M eligibility floor -> the move is not indexable
    assert find_large_moves(stats, sectors, min_traded_value=10_000_000).empty
    # with a lower floor it is one, unless the day before it has no price
    assert len(find_large_moves(stats, sectors, min_traded_value=1_000_000)) == 1
    gap = stats[stats["date"] != dates[29]]
    assert find_large_moves(gap, sectors, min_traded_value=1_000_000).empty
    assert not find_large_moves(stats, sectors, min_traded_value=1_000_000).empty
