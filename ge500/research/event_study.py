"""Event study: measuring the market reaction around a dated update.

This is the strongest causal evidence the data can support, and it is still not
proof. What an event study establishes is that the move around a date is large
relative to that series' own normal behaviour. Combining that with (a) a date
fixed in advance by Jagex rather than chosen by us, (b) a mechanism stated
before looking at the result, and (c) consistency across similar events, gets
close to a causal argument — but confounders (other updates the same week,
seasonality, unrelated news) are never ruled out by this method alone.

Language rule enforced by the callers: results are reported as "the market
reaction around X was Y", never "X caused Y".
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class EventResult:
    label: str
    event_date: pd.Timestamp
    series_name: str
    # abnormal return = series return minus benchmark return over the window
    windows: dict[str, float] = field(default_factory=dict)          # e.g. "0..+1"
    abnormal: dict[str, float] = field(default_factory=dict)
    z_scores: dict[str, float] = field(default_factory=dict)
    percentiles: dict[str, float] = field(default_factory=dict)
    pre_level: float | None = None
    post_levels: dict[str, float] = field(default_factory=dict)
    benchmark_name: str | None = None
    n_reference_windows: int = 0
    # every horizon asked for, also those the series doesn't reach yet
    horizons: tuple[str, ...] = ()

    def as_row(self) -> dict:
        row = {"event": self.label, "date": str(self.event_date.date()),
               "series": self.series_name, "benchmark": self.benchmark_name,
               "reference_windows": self.n_reference_windows}
        for key in self.horizons or self.windows:
            row[f"return_{key}"] = self.windows.get(key, np.nan)
            row[f"abnormal_{key}"] = self.abnormal.get(key, np.nan)
            row[f"z_{key}"] = self.z_scores.get(key, np.nan)
            row[f"pctile_{key}"] = self.percentiles.get(key, np.nan)
        return row


# Horizons measured from the day before the event (so the event day itself is
# inside every window). Stated in advance, identical for every event.
HORIZONS = {"1d": 1, "3d": 3, "7d": 7, "30d": 30}


def study(series: pd.Series, event_date: pd.Timestamp, label: str,
          benchmark: pd.Series | None = None,
          horizons: dict[str, int] | None = None) -> EventResult | None:
    """Measure `series` around `event_date`, optionally net of a benchmark.

    The z-score compares each window's return to the distribution of ALL
    same-length windows in the series' own history, so "unusual" means unusual
    for this series rather than unusual in the abstract.
    """
    horizons = horizons or HORIZONS
    s = series.dropna()
    if len(s) < 200:
        return None
    idx = s.index
    if event_date < idx[0] or event_date > idx[-1]:
        return None
    # baseline is the last observation strictly before the event
    prior = s.loc[:event_date - pd.Timedelta(days=1)]
    if prior.empty:
        return None
    base_date, base = prior.index[-1], float(prior.iloc[-1])

    result = EventResult(label=label, event_date=event_date, series_name=series.name or "series",
                         pre_level=base, horizons=tuple(horizons),
                         benchmark_name=(benchmark.name if benchmark is not None else None))

    for key, days in horizons.items():
        end = event_date + pd.Timedelta(days=days - 1)
        if idx[-1] < end:
            continue            # not over yet: four days are not "7d"
        window = s.loc[:end]
        if window.empty or window.index[-1] < event_date:
            continue
        level = float(window.iloc[-1])
        ret = level / base - 1.0
        result.windows[key] = ret
        result.post_levels[key] = level

        # reference distribution: every window of the same length in the series
        span = (window.index[-1] - base_date).days
        span = max(span, 1)
        reference = (s / s.shift(span) - 1.0).dropna()
        result.n_reference_windows = len(reference)
        if len(reference) > 30:
            mu, sd = float(reference.mean()), float(reference.std())
            result.z_scores[key] = (ret - mu) / sd if sd > 0 else 0.0
            result.percentiles[key] = float((reference <= ret).mean() * 100)

        if benchmark is not None:
            b = benchmark.dropna()
            bp = b.loc[:base_date]
            bw = b.loc[:end]
            if not bp.empty and not bw.empty:
                bret = float(bw.iloc[-1]) / float(bp.iloc[-1]) - 1.0
                result.abnormal[key] = ret - bret
    return result


def study_many(series: pd.Series, events: pd.DataFrame, benchmark: pd.Series | None = None,
               categories: list[str] | None = None) -> pd.DataFrame:
    """Run `study` for every event in a calendar; returns one row per event."""
    rows = []
    cal = events if categories is None else events[events["category"].isin(categories)]
    for r in cal.itertuples():
        res = study(series, pd.Timestamp(r.date), r.title, benchmark=benchmark)
        if res is not None:
            row = res.as_row()
            row["category"] = r.category
            row["verified"] = bool(r.verified)
            rows.append(row)
    if not rows:          # no calendar, or nothing in it that the series covers
        return pd.DataFrame(columns=["event", "date", "category", "verified",
                                     "return_7d", "abnormal_7d"])
    return pd.DataFrame(rows)


def aggregate_by_category(results: pd.DataFrame, window: str = "7d") -> pd.DataFrame:
    """Average reaction per update category — the closest this data gets to
    testing a general claim like 'new bosses reprice gear'."""
    col = f"abnormal_{window}" if f"abnormal_{window}" in results else f"return_{window}"
    if results.empty or col not in results:
        return pd.DataFrame()
    grouped = (results.groupby("category")[col]
               .agg(events="size", mean_reaction="mean", median_reaction="median",
                    share_negative=lambda s: float((s < 0).mean()))
               .reset_index()
               .sort_values("mean_reaction"))
    return grouped


def nearest_events(events: pd.DataFrame, date: pd.Timestamp,
                   window_days: int = 10) -> pd.DataFrame:
    """Every calendar entry within `window_days` of a market date, with the
    signed offset. Used to expose confounders honestly: if three updates landed
    in the same week, no single one can be credited."""
    if events.empty:
        return pd.DataFrame()
    near = events[(events["date"] - date).abs() <= pd.Timedelta(days=window_days)].copy()
    if near.empty:
        return near
    near["days_from_market_date"] = (near["date"] - date).dt.days
    return near.sort_values("days_from_market_date")[
        ["date", "title", "category", "verified", "days_from_market_date"]]


NEX = pd.Timestamp("2022-01-05")


def week_of(d, date: pd.Timestamp, names: list[str]) -> dict[str, dict[str, float]]:
    """The 7-day return of several indices around one date, also net of GE500 Equal Weight."""
    bench = d.series("GE500 Equal Weight").rename("GE500 Equal Weight")
    out = {}
    for name in names:
        res = study(d.series(name).rename(name), date, name, benchmark=bench)
        if res is not None and "7d" in res.windows:
            out[name] = {"return_7d": res.windows["7d"], "abnormal_7d": res.abnormal.get("7d")}
    return out


def worst_week_began_after_nex(ge: pd.Series) -> bool:
    """Whether the largest weekly move on record is a fall that set in the day after Nex was released."""
    weekly = (ge / ge.shift(7) - 1).dropna()
    if weekly.empty or -weekly.min() < weekly.max():
        return False
    start = weekly.idxmin() - pd.Timedelta(days=7)
    after = NEX + pd.Timedelta(days=1)
    return (abs((start - NEX).days) <= 1 and ge.asof(NEX) >= 0.995 * ge.asof(NEX - pd.Timedelta(days=1))
            and ge.asof(after) < ge.asof(NEX))
