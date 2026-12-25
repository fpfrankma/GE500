"""Source panels: the 2026-09-30 RuneLite -> Jagex switch and the rule that
volume-derived statistics never mix the two populations."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from ge500.analytics.index_engine import IndexConfig, simulate
from ge500.flip.backtest import current_panel_only
from ge500.source_panels import (
    JAGEX, PANELS, RUNELITE, TRANSITION, baseline_days, day_panels,
    interval_panels, panel_of_day, panel_of_interval, panel_rolling_mean, panel_rows,
    segment_ids, volume_window_mask,
)

UTC = timezone.utc
M5, H1, D1 = timedelta(minutes=5), timedelta(hours=1), timedelta(days=1)


def at(h, m=0, day=30):
    return datetime(2026, 9, day, h, m, tzinfo=UTC)


@pytest.mark.parametrize("start,length,expected", [
    (at(10, 0), M5, RUNELITE),       # last 5m interval before the outage
    (at(10, 5), M5, TRANSITION),
    (at(10, 10), M5, TRANSITION),    # the odd partial interval inside the outage
    (at(12, 20), M5, TRANSITION),
    (at(12, 25), M5, JAGEX),         # first interval of the new feed
    (at(9), H1, RUNELITE),
    (at(10), H1, TRANSITION),        # 10:00-11:00 straddles the change
    (at(11), H1, TRANSITION),        # permanently empty at the source
    (at(12), H1, TRANSITION),
    (at(13), H1, JAGEX),
])
def test_interval_classification_around_the_cutover(start, length, expected):
    assert panel_of_interval(start, length) == expected


def test_daily_windows():
    assert panel_of_day(date(2026, 9, 29)) == RUNELITE
    assert panel_of_day(date(2026, 9, 30)) == TRANSITION   # half RuneLite, half Jagex
    assert panel_of_day(date(2026, 10, 1)) == JAGEX


def test_naive_datetimes_are_refused():
    with pytest.raises(ValueError):
        panel_of_interval(datetime(2026, 9, 30, 10), M5)


def test_vectorised_matches_scalar_for_aware_and_naive_stamps():
    stamps = pd.date_range("2026-09-30 08:00", "2026-09-30 15:00", freq="5min", tz="UTC")
    scalar = [panel_of_interval(t.to_pydatetime(), M5) for t in stamps]
    assert list(interval_panels(stamps, M5)) == scalar
    assert list(interval_panels(stamps.tz_localize(None), M5)) == scalar
    days = pd.date_range("2026-09-25", "2026-10-05", freq="D")
    assert list(day_panels(days)) == [panel_of_day(d.date()) for d in days]


def test_panels_are_ordered_and_gap_is_published():
    assert PANELS[0].ends_at < PANELS[1].starts_at
    codes = [r[0] for r in panel_rows()]
    assert codes == [RUNELITE, JAGEX, TRANSITION]


def window(end, days=90):
    return pd.date_range(pd.Timestamp(end) - pd.Timedelta(days=days - 1), end, freq="D")


def test_volume_window_never_mixes_panels_or_uses_the_changeover_day():
    for end in pd.date_range("2026-09-01", "2027-01-31", freq="D"):
        dates = window(end)
        picked = set(day_panels(dates[volume_window_mask(dates, 30)]))
        assert len(picked) == 1 and TRANSITION not in picked, end


def test_volume_window_prefers_newest_panel_once_it_has_enough_days():
    nov27 = window("2026-11-26")                   # the first GE500 rebalance after the switch
    keep = nov27[volume_window_mask(nov27, 30)]
    assert set(day_panels(keep)) == {JAGEX} and keep[0] == pd.Timestamp("2026-10-01")

    early = window("2026-10-15", days=35)          # 20 RuneLite days, 15 Jagex days
    keep = early[volume_window_mask(early, 30)]
    assert set(day_panels(keep)) == {RUNELITE}      # neither qualifies: more days wins


def test_baseline_only_comparable_within_the_latest_days_panel():
    days, panel, ok = baseline_days(window("2026-10-17"), pd.Timestamp("2026-10-17"), 7)
    assert panel == JAGEX and ok and days[0] == pd.Timestamp("2026-10-01")
    days, panel, ok = baseline_days(window("2026-10-04"), pd.Timestamp("2026-10-04"), 7)
    assert panel == RUNELITE and not ok             # 4 Jagex days: no same-panel baseline yet


def test_rolling_mean_restarts_at_the_switch():
    idx = pd.date_range("2026-09-20", "2026-10-10", freq="D")
    daily = pd.Series(np.where(idx >= "2026-09-30", 200.0, 100.0), index=idx)
    out = panel_rolling_mean(daily, window=7, min_periods=4)
    assert pd.Timestamp("2026-09-30") not in out.index           # changeover day skipped
    assert not any(pd.Timestamp(f"2026-10-0{d}") in out.index for d in (1, 2, 3))
    assert (out[:"2026-09-29"] == 100.0).all() and (out["2026-10-04":] == 200.0).all()
    assert segment_ids(idx).isna().sum() == 1


# ---- index selection --------------------------------------------------------------

def synthetic(seed=7):
    rng = np.random.default_rng(seed)
    cal = pd.date_range("2026-05-01", "2026-12-20", freq="D")
    items = list(range(1, 41))
    price = pd.DataFrame(1000 * np.exp(np.cumsum(rng.normal(0, 0.01, (len(cal), len(items))), 0)),
                         index=cal, columns=items)
    units = pd.DataFrame(rng.uniform(500, 5000, (len(cal), len(items))), index=cal, columns=items)
    return price, units


def run_index(price, units, panels=True):
    cfg = IndexConfig(name="T", universe_size=10, weighting="capped_tv", cap=0.2,
                      rebalance="Q", min_history_days=30, min_median_tv=0.0,
                      max_daily_vol=None, winsorize_daily=None)
    return simulate(cfg, price, price * units, unit_volume=units,
                    start=pd.Timestamp("2026-11-27"), volume_panels=panels)


def test_index_weights_ignore_runelite_volumes_once_the_jagex_panel_qualifies():
    price, units = synthetic()
    base = run_index(price, units)
    reb = pd.Timestamp("2026-11-27")
    assert base.volume_panel[reb] == JAGEX

    # Scramble every RuneLite-era and changeover-day volume: weights must not move.
    scrambled = units.copy()
    pre = scrambled.index < "2026-10-01"
    scrambled.loc[pre] = scrambled.loc[pre].to_numpy()[:, ::-1] * 7.3
    other = run_index(price, scrambled)
    pd.testing.assert_series_equal(base.target_weights[reb], other.target_weights[reb])
    pd.testing.assert_series_equal(base.values, other.values)

    # Without panel awareness the same scramble does move them (the test has teeth).
    naive_a = run_index(price, units, panels=False).target_weights[reb]
    naive_b = run_index(price, scrambled, panels=False).target_weights[reb]
    assert not naive_a.sort_index().equals(naive_b.sort_index())


def test_index_without_panels_records_nothing():
    price, units = synthetic()
    assert run_index(price, units, panels=False).volume_panel == {}


# ---- flip ---------------------------------------------------------------------------

def test_flip_window_spanning_the_switch_keeps_only_the_new_panel():
    stamps = pd.date_range("2026-09-30 09:00", "2026-09-30 14:00", freq="5min", tz="UTC")
    bars = pd.DataFrame({"item_id": 1, "interval_start": stamps})
    kept = current_panel_only(bars)
    assert kept["interval_start"].min() == pd.Timestamp("2026-09-30 12:25", tz="UTC")
    assert set(interval_panels(kept["interval_start"], M5)) == {JAGEX}

    later = bars.assign(interval_start=bars["interval_start"] + pd.Timedelta(days=5))
    assert len(current_panel_only(later)) == len(later)   # single panel: untouched


def _doubled_at_the_switch(days: int = 120):
    """One item, trading 1,000 a day before the switch and 2,000 after it; its price never moves."""
    dates = pd.date_range("2026-08-15", periods=days, freq="D")
    units = np.where(dates < pd.Timestamp("2026-09-30"), 1000.0, 2000.0)
    return pd.DataFrame({"item_id": 1, "date": dates, "representative_price": 10.0, "total_volume": units,
                         "traded_value": units * 1e5, "return_1d": 0.0, "volatility_30d": 0.0,
                         "source_quality": "two_sided"})


def test_the_study_scripts_never_mix_two_sources_volumes():
    from ge500.analytics.anomaly import find_large_moves
    from ge500.analytics.characterize import per_item_metrics
    from ge500.analytics.experiments import trading_activity_index
    stats = _doubled_at_the_switch()
    activity = trading_activity_index(stats.set_index("date")[["traded_value"]])
    assert activity.to_numpy() == pytest.approx(100.0)
    assert not activity.index.isin([pd.Timestamp("2026-09-30")]).any()

    for day, usual in (("2026-09-25", 1000.0), ("2026-10-10", 2000.0)):       # a jump on either side of it
        s = stats.copy()
        s.loc[s["date"] == day, "return_1d"] = 0.6
        moves = find_large_moves(s, pd.DataFrame({"item_id": [1], "sector": ["S"]}))
        assert moves["median_vol_30d"].tolist() == [usual] and moves["volume_ratio"].tolist() == [1.0]

    assert per_item_metrics(stats)["median_unit_volume"].tolist() == [2000.0]
    early = per_item_metrics(stats[stats["date"] <= "2026-10-10"])            # ten days of the new source: too few
    assert early["median_unit_volume"].tolist() == [1000.0]


def test_a_change_of_source_is_no_volume_spike(tmp_path):
    from ge500.analytics.compare import Lab
    from ge500.analytics.index_engine import IndexConfig, simulate
    dates = pd.date_range("2026-03-01", periods=290, freq="D")
    price = pd.DataFrame(100.0, index=dates, columns=range(1, 8))
    tv = pd.DataFrame(1e6, index=dates, columns=price.columns)
    tv.loc["2026-09-30":] = 3e6
    tv.loc["2026-06-20":"2026-06-26"] = 1.5e6                                 # the only real one
    lab = Lab.__new__(Lab)
    lab.price, lab.tv = price, tv
    lab.results = {"x": simulate(IndexConfig(name="x", universe_size=5, min_history_days=30, min_median_tv=1.0),
                                 price, tv, volume_panels=True)}
    spikes = lab.interesting_periods("x").query("kind == 'volume_spike'")
    assert spikes.iloc[0]["value"] == 1.5 and str(spikes.iloc[0]["date"]).startswith("2026-06-2")
