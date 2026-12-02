"""Historical event candidates: dates where the market did something unusual.

This module identifies DATES ONLY. It assigns no causes and makes no reference
to game updates — that annotation is a separate, later, human step. Anything
here is a queue entry, not an explanation.

Each candidate is scored by how many standard deviations the day sits from its
own trailing distribution, so a quiet market and a busy market are judged on
their own terms.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

WINDOW = 90        # trailing window for the z-score baseline
MIN_SEPARATION = 14  # days; keeps one event from filling the whole list


def _z(series: pd.Series) -> pd.Series:
    mu = series.rolling(WINDOW, min_periods=30).mean()
    sd = series.rolling(WINDOW, min_periods=30).std()
    return ((series - mu) / sd.replace(0, np.nan))


def _peaks(score: pd.Series, label: str, top: int, ascending: bool,
           detail: dict[str, pd.Series]) -> list[dict]:
    s = score.dropna().sort_values(ascending=ascending)
    picked, rows = [], []
    for date, value in s.items():
        if any(abs((date - p).days) < MIN_SEPARATION for p in picked):
            continue
        picked.append(date)
        row = {"kind": label, "date": date.date(), "z_score": round(float(value), 2)}
        for k, v in detail.items():
            if date in v.index and pd.notna(v.loc[date]):
                row[k] = round(float(v.loc[date]), 4)
        rows.append(row)
        if len(rows) == top:
            break
    return rows


def event_candidates(index_values: pd.Series, breadth: pd.DataFrame,
                     traded_value: pd.DataFrame, price: pd.DataFrame,
                     sector_values: dict[str, pd.Series] | None = None,
                     top: int = 6) -> pd.DataFrame:
    idx = index_values.index
    ret1 = index_values.pct_change()
    ret7 = index_values.pct_change(7)
    vol30 = ret1.rolling(30).std() * np.sqrt(365)
    activity = traded_value.sum(axis=1).reindex(idx)
    dispersion = price.pct_change().clip(-0.5, 0.5).std(axis=1).reindex(idx)
    detail = {"index_return_1d": ret1, "index_return_7d": ret7}

    rows: list[dict] = []
    rows += _peaks(_z(ret1), "single_day_rally", top, False, detail)
    rows += _peaks(_z(ret1), "single_day_selloff", top, True, detail)
    rows += _peaks(_z(ret7), "weekly_rally", top, False, detail)
    rows += _peaks(_z(ret7), "weekly_selloff", top, True, detail)
    rows += _peaks(_z(vol30), "volatility_regime_shift", top, False, detail)
    rows += _peaks(_z(activity), "liquidity_event", top, False,
                   {**detail, "traded_value_gp": activity})
    rows += _peaks(_z(dispersion), "dispersion_event", top, False, detail)

    if breadth is not None and "pct_up" in breadth:
        b = breadth.reindex(idx)
        # Breadth divergence: the index moves one way while the majority of
        # constituents move the other. Score is signed so that NEGATIVE means
        # disagreement, and we take the most negative.
        tilt = b["pct_up"] - 0.5
        magnitude = ret1.abs() * tilt.abs()
        disagree = np.sign(ret1) != np.sign(tilt)
        signed = magnitude.where(~disagree, -magnitude)
        rows += _peaks(_z(signed), "breadth_divergence", top, True,
                       {**detail, "pct_up": b["pct_up"]})

    if sector_values:
        sec_ret = pd.DataFrame({k: v.pct_change() for k, v in sector_values.items()})
        rotation = sec_ret.max(axis=1) - sec_ret.min(axis=1)
        rows += _peaks(_z(rotation), "sector_rotation", top, False,
                       {**detail, "best_minus_worst_sector": rotation})

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["abs_z"] = out["z_score"].abs()
    return out.sort_values("abs_z", ascending=False).drop(columns="abs_z").reset_index(drop=True)
