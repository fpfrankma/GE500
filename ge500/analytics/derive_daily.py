"""Derive daily_price_stats from source daily observations.

Deterministic and reproducible: recomputes the requested date range purely from
price_observations_daily and replaces derived rows. Source tables are never
modified. All rolling statistics are TRAILING on a calendar-day axis (windows
are calendar days, not trading days), so no future information can enter any
value dated T.

representative_price ("blended daily price"):
    both sides traded:   (avg_high*vol_high + avg_low*vol_low) / (vol_high+vol_low)
    one side traded:     that side's average
    volumes both zero:   plain mean of the available side averages
This is NOT claimed to be VWAP: it would equal daily VWAP only if the source's
side-averages were unit-weighted, which the source does not guarantee.
"""

from __future__ import annotations

import logging
from datetime import date

import numpy as np
import pandas as pd
import psycopg

from ge500.analytics import data as adata
from ge500.ingest.runs import IngestRun

log = logging.getLogger(__name__)


def blended_price(df: pd.DataFrame) -> pd.Series:
    high, low = df["avg_high_price"], df["avg_low_price"]
    vh = df["high_price_volume"].astype("float64")
    vl = df["low_price_volume"].astype("float64")
    vh_eff = vh.where(high.notna(), 0.0)
    vl_eff = vl.where(low.notna(), 0.0)
    denom = vh_eff + vl_eff
    weighted = (high.fillna(0) * vh_eff + low.fillna(0) * vl_eff) / denom.replace(0, np.nan)
    fallback = pd.concat([high, low], axis=1).mean(axis=1, skipna=True)  # zero-volume days
    return weighted.fillna(fallback)


def quality(df: pd.DataFrame) -> pd.Series:
    two = df["avg_high_price"].notna() & df["avg_low_price"].notna()
    one = df["avg_high_price"].notna() ^ df["avg_low_price"].notna()
    out = pd.Series("zero_volume", index=df.index)
    out[one] = "one_sided"
    out[two] = "two_sided"
    return out


def compute_stats(observations: pd.DataFrame) -> pd.DataFrame:
    """Full stats frame from a source-observation frame (see load_daily_observations)."""
    obs = observations.copy()
    obs["representative_price"] = blended_price(obs)
    obs["source_quality"] = quality(obs)
    obs["total_volume"] = obs["high_price_volume"] + obs["low_price_volume"]
    obs["traded_value"] = (
        (obs["avg_high_price"] * obs["high_price_volume"]).fillna(0)
        + (obs["avg_low_price"] * obs["low_price_volume"]).fillna(0)
    )

    # Calendar-indexed wide matrix of the blended price for rolling stats.
    price = obs.pivot(index="date", columns="item_id", values="representative_price")
    price.index = pd.to_datetime(price.index)
    price = price.reindex(pd.date_range(price.index.min(), price.index.max(), freq="D"))
    price = price.astype("float64")

    r1 = price / price.shift(1) - 1.0     # exact calendar lags only; gaps stay NULL
    r7 = price / price.shift(7) - 1.0
    r30 = price / price.shift(30) - 1.0

    derived_wide = {
        "return_1d": r1,
        "return_7d": r7,
        "return_30d": r30,
        "volatility_7d": r1.rolling(7, min_periods=5).std(),
        "volatility_30d": r1.rolling(30, min_periods=15).std(),
        "moving_average_7d": price.rolling(7, min_periods=4).mean(),
        "moving_average_30d": price.rolling(30, min_periods=15).mean(),
        "high_30d": price.rolling(30, min_periods=1).max(),
        "low_30d": price.rolling(30, min_periods=1).min(),
        "observation_count": price.notna().rolling(30, min_periods=1).sum(),
    }
    long = obs.set_index(["item_id", "date"])
    for name, mat in derived_wide.items():
        stacked = mat.stack()
        stacked.index = stacked.index.set_names(["date", "item_id"]).swaplevel()
        stacked.index = pd.MultiIndex.from_arrays(
            [stacked.index.get_level_values(0), stacked.index.get_level_values(1).date],
            names=["item_id", "date"])
        long[name] = stacked

    long = long.reset_index().rename(columns={
        "avg_high_price": "avg_high", "avg_low_price": "avg_low",
        "high_price_volume": "volume_high", "low_price_volume": "volume_low",
        "provenance": "source_provenance"})
    long["observation_count"] = long["observation_count"].fillna(0).astype(int)
    return long


def derive(conn: psycopg.Connection) -> tuple[int, date, date]:
    with IngestRun(conn, "analytics_derive", endpoint=None) as run:
        observations = adata.load_daily_observations(conn)
        if observations.empty:
            raise ValueError("no source daily observations to derive from")
        run.rows_received = len(observations)
        stats = compute_stats(observations)
        start, end = stats["date"].min(), stats["date"].max()
        written = adata.write_stats(conn, stats, start, end)
        run.rows_inserted = written
    log.info("derived %d daily_price_stats rows covering %s..%s", written, start, end)
    return written, start, end
