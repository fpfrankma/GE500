"""Long-run (2015-2026) index dataset built from the Weirdgloop history.

Provenance is decided per period by what the data can actually support:

  2019-01-01 onward   volume coverage >=90% in every year (MIN_VOLUME_COVERAGE;
                      2021 is the lowest at ~90%) -> traded value = price*volume
                      is reconstructible, so the full recommended methodology runs.
                      Tier: RECONSTRUCTED (survivorship-biased universe).
  before 2019-01-01   volume coverage 0-14% -> traded value CANNOT be computed.
                      Only weighting schemes that need no volume (equal weight)
                      are honest here. Tier: BACKCAST.

Nothing in this module invents a volume figure for a day the source did not
report one.
"""

from __future__ import annotations

import logging

import pandas as pd
import psycopg

from ge500.analytics.sources import MIN_VOLUME_COVERAGE, TIER_BACKCAST, TIER_RECONSTRUCTED

log = logging.getLogger(__name__)

# First date from which price*volume is reconstructible; derived, not assumed —
# see longrun_start_date().
DEFAULT_TV_START = pd.Timestamp("2019-01-01")


def longrun_start_date(conn: psycopg.Connection) -> pd.Timestamp:
    """First 1 January from which annual volume coverage stays above the bar."""
    cov = pd.read_sql(
        """SELECT extract(year from date)::int AS year,
                  count(volume)::float / count(*) AS coverage
           FROM daily_prices_weirdgloop GROUP BY 1 ORDER BY 1""", conn)
    good = cov[cov["coverage"] >= MIN_VOLUME_COVERAGE]["year"]
    if good.empty:
        raise ValueError("no year has sufficient volume coverage")
    # require every subsequent year to also clear the bar
    for year in good:
        if (cov[cov["year"] >= year]["coverage"] >= MIN_VOLUME_COVERAGE).all():
            return pd.Timestamp(f"{int(year)}-01-01")
    return pd.Timestamp(f"{int(good.iloc[-1])}-01-01")


def load_matrices(conn: psycopg.Connection, start: pd.Timestamp | None = None,
                  exclude: set[int] | None = None
                  ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (price, traded_value, unit_volume) on a full daily calendar.

    traded_value/unit_volume are NaN wherever the source reported no volume;
    they are never filled with zero, because "no volume reported" and "no
    trading" are different statements and only the source knows which.
    """
    df = pd.read_sql(
        """SELECT item_id, date, price, volume FROM daily_prices_weirdgloop
           WHERE (%(s)s::date IS NULL OR date >= %(s)s)""",
        conn, params={"s": None if start is None else start.date()})
    if df.empty:
        raise RuntimeError("daily_prices_weirdgloop is empty: run `python -m ge500 backfill weirdgloop` first")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce")
    if exclude:
        df = df[~df["item_id"].isin(exclude)]
    df["traded_value"] = df["price"] * df["volume"]

    def wide(col):
        m = df.pivot(index="date", columns="item_id", values=col)
        m.index = pd.to_datetime(m.index)
        return m.reindex(pd.date_range(m.index.min(), m.index.max(), freq="D")).astype(float)

    price = wide("price")
    return price, wide("traded_value"), wide("volume")


def provenance_for(date: pd.Timestamp, tv_start: pd.Timestamp,
                   observed_start: pd.Timestamp | None) -> str:
    from ge500.analytics.sources import TIER_OBSERVED
    if observed_start is not None and date >= observed_start:
        return TIER_OBSERVED
    return TIER_RECONSTRUCTED if date >= tv_start else TIER_BACKCAST


def annual_metrics(values: pd.Series, weights: pd.DataFrame,
                   turnover: pd.Series) -> pd.DataFrame:
    """Per-calendar-year behaviour of one index run."""
    import numpy as np

    rows = []
    for year, v in values.groupby(values.index.year):
        if len(v) < 30:
            continue
        r = v.pct_change().dropna()
        w = weights.loc[weights.index.year == year]
        hhi = (w ** 2).sum(axis=1)
        tno = turnover[turnover.index.year == year] if len(turnover) else pd.Series(dtype=float)
        rows.append({
            "year": int(year),
            "return": round(float(v.iloc[-1] / v.iloc[0] - 1), 4),
            "ann_volatility": round(float(r.std() * np.sqrt(365)), 4),
            "max_drawdown": round(float((v / v.cummax() - 1).min()), 4),
            "avg_effective_n": round(float((1.0 / hhi).mean()), 1) if len(w) else None,
            "avg_top1_weight": round(float(w.max(axis=1).mean()), 4) if len(w) else None,
            "avg_top10_weight": round(
                float(w.apply(lambda row: row.nlargest(10).sum(), axis=1).mean()), 4)
            if len(w) else None,
            "turnover": round(float(tno.sum()), 4) if len(tno) else None,
            "constituents": int(w.notna().sum(axis=1).mean()) if len(w) else None,
        })
    return pd.DataFrame(rows)
