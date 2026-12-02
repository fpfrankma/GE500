"""Wiki vs Weirdgloop source policy and characterisation.

The two historical sources are NOT the same measurement and are never merged
into one series:

  wiki real-time feed (price_observations_*)
      Derived from actual trades: reported by RuneLite clients until
      2026-09-30, supplied by Jagex for all game clients since (two source
      panels with different volume coverage; ge500/source_panels.py). Our
      representative price is a volume-weighted blend of the instant-buy and
      instant-sell side averages. Traded value is
          avg_high*vol_high + avg_low*vol_low.

  Weirdgloop (daily_prices_weirdgloop)
      The wiki's own database of the OFFICIAL in-game Grand Exchange guide
      price, one point per item-day back to 2015, plus a daily volume figure
      from 2018/2019 onward. Traded value can only be estimated as
          guide_price * volume,
      which is a different estimator: one price for the whole day rather than
      side averages, and a volume series whose exact definition is the game's,
      not ours.

Because the estimators differ, a series built from Weirdgloop is labelled with
its own provenance tier and is never spliced into an observed series without an
explicit, documented transition.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
import psycopg

log = logging.getLogger(__name__)

# Provenance tiers for any published index value.
TIER_OBSERVED = "OBSERVED"            # rows our collector fetched from the live feed
TIER_RECONSTRUCTED = "RECONSTRUCTED"  # source's own contemporaneous history, full methodology
TIER_BACKCAST = "BACKCAST"            # methodology not reconstructible; substitute used

# Volume coverage below this fraction means traded-value weighting cannot be
# honestly reconstructed for that period.
MIN_VOLUME_COVERAGE = 0.90


def volume_coverage_by_year(conn: psycopg.Connection) -> pd.DataFrame:
    df = pd.read_sql(
        """SELECT extract(year from date)::int AS year,
                  count(*) AS rows,
                  count(volume) AS rows_with_volume,
                  count(DISTINCT item_id) AS items
           FROM daily_prices_weirdgloop GROUP BY 1 ORDER BY 1""", conn)
    df["volume_coverage"] = (df["rows_with_volume"] / df["rows"]).round(4)
    df["traded_value_reconstructible"] = df["volume_coverage"] >= MIN_VOLUME_COVERAGE
    return df


def overlap_comparison(conn: psycopg.Connection) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compare the two sources on overlapping item-days.

    Returns (percentiles_overall, percentiles_by_bucket) where buckets cut by
    year and by item liquidity.
    """
    df = pd.read_sql(
        """SELECT w.item_id, w.date, w.price AS wg_price,
                  s.representative_price AS wiki_price,
                  s.traded_value, abs(s.return_1d) AS abs_move
           FROM daily_prices_weirdgloop w
           JOIN daily_price_stats s USING (item_id, date)
           WHERE s.representative_price > 0 AND w.price > 0""", conn)
    for c in ("wg_price", "wiki_price", "traded_value", "abs_move"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["rel_diff"] = (df["wg_price"] - df["wiki_price"]).abs() / df["wiki_price"]
    df["year"] = pd.to_datetime(df["date"]).dt.year

    pct = [0.5, 0.9, 0.95, 0.99]
    overall = pd.DataFrame({
        "metric": ["item_days", "median", "p90", "p95", "p99", "max",
                   "pct_over_5pct", "pct_over_25pct"],
        "value": [
            len(df), *[round(float(df["rel_diff"].quantile(p)), 5) for p in pct],
            round(float(df["rel_diff"].max()), 4),
            round(float((df["rel_diff"] > 0.05).mean()), 5),
            round(float((df["rel_diff"] > 0.25).mean()), 5),
        ]})

    # liquidity buckets from each item's median traded value on overlapping days
    liq = df.groupby("item_id")["traded_value"].median()
    edges = [0, 1e6, 1e7, 1e8, 1e9, np.inf]
    labels = ["<1M", "1M-10M", "10M-100M", "100M-1B", ">1B"]
    df["liquidity_bucket"] = pd.cut(df["item_id"].map(liq), bins=edges, labels=labels)
    # is the day itself a large-move day? source disagreement should be worst there
    df["move_bucket"] = np.where(df["abs_move"].abs() > 0.10, "move>10%", "quiet")

    rows = []
    for key, group in [("year", df.groupby("year")),
                       ("liquidity", df.groupby("liquidity_bucket", observed=True)),
                       ("move_size", df.groupby("move_bucket"))]:
        for name, g in group:
            rows.append({
                "dimension": key, "bucket": str(name), "item_days": len(g),
                "median_rel_diff": round(float(g["rel_diff"].median()), 5),
                "p90": round(float(g["rel_diff"].quantile(0.90)), 5),
                "p99": round(float(g["rel_diff"].quantile(0.99)), 5),
            })
    return overall, pd.DataFrame(rows)


def universe_churn(conn: psycopg.Connection) -> pd.DataFrame:
    """Floor estimate of survivorship bias.

    We can only query Weirdgloop for items in TODAY'S mapping, so any item that
    was tradeable historically and is not tradeable now is entirely invisible to
    us. What we CAN see is items still in the mapping whose price history has
    already stopped — a lower bound on how much the tradeable universe churns.
    """
    df = pd.read_sql(
        """SELECT item_id, min(date) AS first_date, max(date) AS last_date,
                  count(*) AS days
           FROM daily_prices_weirdgloop GROUP BY item_id""", conn)
    latest = pd.to_datetime(df["last_date"]).max()
    df["dormant_days"] = (latest - pd.to_datetime(df["last_date"])).dt.days
    out = []
    for label, cutoff in [("stopped >30d ago", 30), ("stopped >180d ago", 180),
                          ("stopped >365d ago", 365)]:
        out.append({"measure": label, "items": int((df["dormant_days"] > cutoff).sum())})
    out.append({"measure": "items with any history", "items": len(df)})
    out.append({"measure": "items first seen after 2019-01-01",
                "items": int((pd.to_datetime(df["first_date"]) > "2019-01-01").sum())})
    return pd.DataFrame(out)
