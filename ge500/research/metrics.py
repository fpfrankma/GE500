"""Deterministic measurements used by every finder.

These are the only place market statistics are computed for research output.
Each function is pure: same inputs, same numbers, every run.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 365.25


def pct_change(series: pd.Series, start: pd.Timestamp | None = None,
               end: pd.Timestamp | None = None) -> float | None:
    """Total return between two dates, using the last value at or before each."""
    s = series.dropna()
    if s.empty:
        return None
    a = s.loc[:start].iloc[-1] if start is not None and (s.index <= start).any() else s.iloc[0]
    b = s.loc[:end].iloc[-1] if end is not None and (s.index <= end).any() else s.iloc[-1]
    if a == 0:
        return None
    return float(b / a - 1.0)


def annualised(series: pd.Series) -> float | None:
    s = series.dropna()
    if len(s) < 2 or s.iloc[0] <= 0:
        return None
    years = (s.index[-1] - s.index[0]).days / TRADING_DAYS
    if years <= 0:
        return None
    return float((s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1)


def max_drawdown(series: pd.Series) -> tuple[float, pd.Timestamp, pd.Timestamp]:
    """Deepest peak-to-trough decline, with the peak and trough dates."""
    s = series.dropna()
    if len(s) < 2:
        return 0.0, s.index[0] if len(s) else None, s.index[0] if len(s) else None
    peak = s.cummax()
    dd = s / peak - 1.0
    trough = dd.idxmin()
    peak_date = s.loc[:trough].idxmax()
    return float(dd.min()), peak_date, trough


def realised_vol(series: pd.Series, window: int = 30) -> pd.Series:
    return series.pct_change().rolling(window).std() * np.sqrt(TRADING_DAYS)


def calendar_year_returns(series: pd.Series) -> pd.DataFrame:
    """Return per calendar year, using the first value of the series for the
    partial first year and the last available value for the partial last."""
    s = series.dropna()
    rows = []
    for year, group in s.groupby(s.index.year):
        prior = s.loc[:group.index[0]]
        base = prior.iloc[-2] if len(prior) >= 2 else group.iloc[0]
        rows.append({
            "year": int(year),
            "start": float(base),
            "end": float(group.iloc[-1]),
            "return": float(group.iloc[-1] / base - 1.0) if base else None,
            "partial": bool(group.index[0].day_of_year > 3 or group.index[-1].day_of_year < 360),
        })
    return pd.DataFrame(rows)


def rolling_extreme_rank(series: pd.Series, value: float, window_days: int) -> float:
    """Percentile of `value` among all non-overlapping-ish windows of the same
    length in the series' own history. Used for the rarity score."""
    s = series.dropna()
    if len(s) < window_days * 2:
        return 50.0
    changes = (s / s.shift(window_days) - 1.0).dropna()
    if changes.empty:
        return 50.0
    if value >= 0:
        return float((changes <= value).mean() * 100)
    return float((changes >= value).mean() * 100)


def divergence_series(a: pd.Series, b: pd.Series) -> pd.Series:
    """Daily return difference between two indices on shared dates."""
    ra, rb = a.pct_change(), b.pct_change()
    common = ra.index.intersection(rb.index)
    return (ra.loc[common] - rb.loc[common]).dropna()


def cumulative_gap(a: pd.Series, b: pd.Series) -> float | None:
    """Difference in total return over the common window."""
    common = a.dropna().index.intersection(b.dropna().index)
    if len(common) < 2:
        return None
    sa, sb = a.loc[common], b.loc[common]
    return float((sa.iloc[-1] / sa.iloc[0]) - (sb.iloc[-1] / sb.iloc[0]))


def basket_index(values: pd.DataFrame, columns: list[str]) -> pd.Series:
    """Unweighted mean of several indices, each normalised to its own first
    common observation. Stated as an average of sector indices, never as a
    traded-value-weighted aggregate."""
    cols = [c for c in columns if c in values.columns]
    if not cols:
        return pd.Series(dtype=float)
    frame = values[cols].dropna()
    if frame.empty:
        return pd.Series(dtype=float)
    return (frame / frame.iloc[0]).mean(axis=1)


def deflate(series: pd.Series, deflator: pd.Series) -> pd.Series:
    """Express `series` in units of `deflator`, both rebased to 1 at the first
    shared date. Used for real (Bond-relative) comparisons."""
    common = series.dropna().index.intersection(deflator.dropna().index)
    if len(common) < 2:
        return pd.Series(dtype=float)
    s = series.loc[common] / series.loc[common].iloc[0]
    d = deflator.loc[common] / deflator.loc[common].iloc[0]
    return s / d


def contribution_totals(contrib: pd.DataFrame, index_code: str,
                        start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Sum each item's daily contribution over a window.

    Summing daily contributions approximates the cumulative attribution; it is
    exact only to first order because it ignores compounding between days. The
    approximation is disclosed wherever the number is published.
    """
    df = contrib[(contrib["index_code"] == index_code)
                 & (contrib["date"] >= start) & (contrib["date"] <= end)]
    if df.empty:
        return pd.DataFrame()
    out = (df.groupby(["item_id", "name", "sector"], dropna=False)
             .agg(contribution=("contribution", "sum"),
                  avg_weight=("weight", "mean"),
                  days=("contribution", "size"))
             .reset_index()
             .sort_values("contribution"))
    return out


def item_price_change(wg: pd.DataFrame, start: pd.Timestamp,
                      end: pd.Timestamp) -> pd.DataFrame:
    """Price change per item between two dates from the long-run source.

    Only items priced on BOTH dates are returned, which is itself a
    survivorship filter and is disclosed by the caller.
    """
    window = wg[(wg["date"] >= start - pd.Timedelta(days=7))
                & (wg["date"] <= end + pd.Timedelta(days=1))]
    if window.empty:
        return pd.DataFrame()
    first = (window[window["date"] <= start + pd.Timedelta(days=7)]
             .sort_values("date").groupby("item_id").last())
    last = (window[window["date"] >= end - pd.Timedelta(days=7)]
            .sort_values("date").groupby("item_id").last())
    joined = first[["name", "sector", "price"]].join(
        last[["price"]], rsuffix="_end", how="inner")
    joined = joined[(joined["price"] > 0) & (joined["price_end"] > 0)]
    joined["change"] = joined["price_end"] / joined["price"] - 1.0
    return joined.reset_index()


def breadth_divergences(index: pd.Series, breadth: pd.DataFrame,
                        min_gap: float = 0.15) -> pd.DataFrame:
    """Days where the index direction disagrees with the majority of items."""
    b = breadth.reindex(index.index)
    ret = index.pct_change()
    frame = pd.DataFrame({"index_return": ret, "pct_up": b["pct_up"],
                          "n": b["n_comparable"]}).dropna()
    frame["tilt"] = frame["pct_up"] - 0.5
    frame["disagree"] = np.sign(frame["index_return"]) != np.sign(frame["tilt"])
    frame["gap"] = frame["tilt"].abs()
    return frame[frame["disagree"] & (frame["gap"] >= min_gap)].copy()


def clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return float(max(lo, min(hi, value)))


def scale(value: float, full: float) -> float:
    """Map an absolute magnitude to 0-100, saturating at `full`."""
    if full <= 0:
        return 0.0
    return clamp(abs(value) / full * 100.0)
