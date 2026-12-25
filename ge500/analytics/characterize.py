"""Empirical market characterization: what does "liquid" actually mean in the
OSRS Grand Exchange? Produces per-item metrics, percentile tables, and
data-driven liquidity tiers (tiers are defined by observed percentiles of
median daily traded value, not invented thresholds)."""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from ge500.source_panels import baseline_days

log = logging.getLogger(__name__)

PERCENTILES = [0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99]

# Tier boundaries as percentiles of median daily traded value among items that
# trade at all. Labels only; the percentile values are reported alongside.
TIER_BOUNDS = [
    ("extremely_liquid", 0.95),
    ("liquid", 0.75),
    ("moderately_traded", 0.50),
    ("thinly_traded", 0.25),
    ("marginal", 0.0),
]


def per_item_metrics(stats: pd.DataFrame, window_days: int = 90) -> pd.DataFrame:
    """Trailing-window per-item metrics from the daily_price_stats frame."""
    end = stats["date"].max()
    start = end - pd.Timedelta(days=window_days - 1).to_pytimedelta()
    win = stats[stats["date"] >= start]
    g = win.groupby("item_id")
    # Volumes of one source only: before and after a change of source they count different trades.
    days, _panel, _same = baseline_days(pd.to_datetime(win["date"]), pd.Timestamp(end), window_days // 3)
    volumes = win[pd.to_datetime(win["date"]).isin(days)].groupby("item_id")

    first_ever = stats.groupby("item_id")["date"].min()
    metrics = pd.DataFrame({
        "median_traded_value": volumes["traded_value"].median(),
        "mean_traded_value": volumes["traded_value"].mean(),
        "median_unit_volume": volumes["total_volume"].median(),
        "trading_days": g["date"].count(),
        "trading_day_frac": g["date"].count() / window_days,
        "median_price": g["representative_price"].median(),
        "median_volatility_30d": g["volatility_30d"].median(),
        "one_sided_frac": g.apply(
            lambda x: (x["source_quality"] != "two_sided").mean(), include_groups=False),
    })
    metrics["history_days"] = (
        pd.Timestamp(end) - pd.to_datetime(first_ever.reindex(metrics.index))
    ).dt.days
    return metrics


def add_spread(metrics: pd.DataFrame, observations: pd.DataFrame,
               window_days: int = 90) -> pd.DataFrame:
    end = observations["date"].max()
    start = end - pd.Timedelta(days=window_days - 1).to_pytimedelta()
    win = observations[(observations["date"] >= start)
                       & observations["avg_high_price"].notna()
                       & observations["avg_low_price"].notna()].copy()
    mid = (win["avg_high_price"] + win["avg_low_price"]) / 2
    win["rel_spread"] = (win["avg_high_price"] - win["avg_low_price"]) / mid
    metrics["median_rel_spread"] = win.groupby("item_id")["rel_spread"].median()
    return metrics


def percentile_table(metrics: pd.DataFrame) -> pd.DataFrame:
    cols = ["median_traded_value", "median_unit_volume", "trading_day_frac",
            "median_price", "median_volatility_30d", "median_rel_spread",
            "one_sided_frac", "history_days"]
    return metrics[cols].describe(percentiles=PERCENTILES).T


def assign_tiers(metrics: pd.DataFrame) -> tuple[pd.Series, dict[str, float]]:
    trading = metrics[metrics["median_traded_value"] > 0]
    bounds = {}
    tiers = pd.Series("no_trades", index=metrics.index)
    for label, pct in TIER_BOUNDS:
        bounds[label] = float(trading["median_traded_value"].quantile(pct)) if pct else 0.0
    for label, pct in TIER_BOUNDS:  # descending
        cutoff = bounds[label]
        mask = (metrics["median_traded_value"] >= cutoff) & (tiers == "no_trades") \
            if pct == 0.0 else (metrics["median_traded_value"] >= cutoff) & tiers.isin(["no_trades"])
        tiers[mask & (metrics["median_traded_value"] > 0)] = label
    return tiers, bounds


def pathological(metrics: pd.DataFrame) -> pd.Series:
    """Items whose data is too sparse or degenerate to index safely."""
    return (
        (metrics["trading_day_frac"] < 0.5)
        | (metrics["one_sided_frac"] > 0.5)
        | (metrics["median_rel_spread"] > 0.25)
        # persistently inverted side-averages (instant-sell above instant-buy)
        # indicate broken/manipulated price formation
        | (metrics["median_rel_spread"] < -0.05)
        | (metrics["median_traded_value"] <= 0)
        | metrics["median_traded_value"].isna()
    )
