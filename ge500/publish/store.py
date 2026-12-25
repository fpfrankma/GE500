"""Persist published series and read models into the database."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict

import numpy as np
import pandas as pd
import psycopg

from ge500.analytics.index_engine import recommended_config
from ge500.publish.series import (
    BASE_VALUE, Datasets, PublishedIndex, TIER_BACKCAST, sector_slug,
)
from ge500.analytics.methodology_doc import VERSION
from ge500.source_panels import baseline_days, day_panels, panel_rolling_mean, panel_rows

log = logging.getLogger(__name__)

CONTRIBUTION_DAYS = 120
# Same-panel days needed before the snapshot's volume baseline (and with it the
# "unusual volume" ratio) is computed from the current source panel.
SNAPSHOT_PANEL_MIN_DAYS = 7


def slugify(name: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return out or "item"


def _clean(value):
    if value is None:
        return None
    if isinstance(value, (np.floating, float)):
        return None if not np.isfinite(value) else float(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def upsert_index(conn: psycopg.Connection, idx: PublishedIndex) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO indices (code, name, kind, sector, description,
                                    methodology_version, config_json, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, now())
               ON CONFLICT (code) DO UPDATE SET
                   name = EXCLUDED.name, kind = EXCLUDED.kind,
                   sector = EXCLUDED.sector, description = EXCLUDED.description,
                   methodology_version = EXCLUDED.methodology_version,
                   config_json = EXCLUDED.config_json, updated_at = now()
               RETURNING index_id""",
            (idx.code, idx.name, idx.kind, idx.sector, idx.description,
             VERSION, json.dumps(asdict(idx.config))))
        return cur.fetchone()[0]


def write_values(conn: psycopg.Connection, ds: Datasets, idx: PublishedIndex,
                 index_id: int) -> int:
    values = idx.values
    rets = values.pct_change()
    metrics = idx.metrics.reindex(values.index) if idx.metrics is not None else None

    # Where two histories meet on the junction day, its level and return still come from the older one
    wiki_from = idx.junction
    if wiki_from is not None and values.index[0] < wiki_from:
        wiki_from += pd.Timedelta(days=1)
    rows = []
    for date, value in values.items():
        if idx.forced_tier:
            tier, source = idx.forced_tier, "weirdgloop"
        else:
            tier, source = ds.provenance_of(date, wiki_from)
        m = metrics.loc[date] if metrics is not None and date in metrics.index else None
        rows.append((
            index_id, date.date(), _clean(value), _clean(rets.get(date)),
            _clean(None if m is None else m.get("constituents")),
            _clean(None if m is None else m.get("effective_n")),
            _clean(None if m is None else m.get("top1_weight")),
            _clean(None if m is None else m.get("top10_weight")),
            tier, source))
    with conn.cursor() as cur:
        cur.execute("DELETE FROM index_values WHERE index_id = %s", (index_id,))
        cur.executemany(
            """INSERT INTO index_values (index_id, date, value, ret_1d, constituents,
                   effective_n, top1_weight, top10_weight, provenance, source)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", rows)
    return len(rows)


def write_constituents(conn: psycopg.Connection, idx: PublishedIndex, index_id: int) -> int:
    if idx.recent is None:
        return 0
    rows = []
    for effective_date, weights in idx.recent.target_weights.items():
        cap = idx.recent.caps.get(effective_date, idx.config.cap)
        ordered = weights.sort_values(ascending=False)
        for rank, (item_id, weight) in enumerate(ordered.items(), start=1):
            rows.append((index_id, effective_date.date(), int(item_id), float(weight),
                         rank, bool(cap and weight >= cap - 1e-9)))
    with conn.cursor() as cur:
        cur.execute("DELETE FROM index_constituents WHERE index_id = %s", (index_id,))
        cur.executemany(
            """INSERT INTO index_constituents
                   (index_id, effective_date, item_id, weight, rank, capped)
               VALUES (%s,%s,%s,%s,%s,%s)""", rows)
    return len(rows)


def write_contributions(conn: psycopg.Connection, ds: Datasets, idx: PublishedIndex,
                        index_id: int) -> int:
    """How much each constituent moved the index, for the trailing window the site shows.

    From the engine itself, so a day adds up to the index return of that day, on a rebalance day and while the
    circuit breaker holds a price back too.
    """
    if idx.recent is None:
        return 0
    w = idx.recent.weights
    if w.empty:
        return 0
    window = w.index[-CONTRIBUTION_DAYS:]
    contrib = idx.recent.contributions.loc[window]
    # The weight each one went into the day with, so that weight times return is the contribution. The engine's
    # weights are those after the day's move; what they were before follows from the contribution itself.
    growth = (idx.recent.values / idx.recent.values.shift(1)).loc[window]
    weights = w.loc[window].mul(growth, axis=0) - contrib

    rows = []
    for date in window:
        c = contrib.loc[date].dropna()
        if c.empty:
            continue
        wd = weights.loc[date]
        for item_id, value in c.items():
            if not np.isfinite(value):
                continue
            rows.append((index_id, date.date(), int(item_id),
                         _clean(wd.get(item_id)) or 0.0, float(value)))
    with conn.cursor() as cur:
        cur.execute("DELETE FROM index_contributions WHERE index_id = %s", (index_id,))
        cur.executemany(
            """INSERT INTO index_contributions (index_id, date, item_id, weight, contribution)
               VALUES (%s,%s,%s,%s,%s)""", rows)
    return len(rows)


def write_breadth(conn: psycopg.Connection, market: pd.DataFrame,
                  sectors: pd.DataFrame) -> int:
    rows = []
    for date, r in market.iterrows():
        rows.append(("MARKET", date.date(), int(r["n_comparable"]),
                     _clean(r.get("pct_up")), _clean(r.get("pct_down")),
                     _clean(r.get("pct_unchanged")), _clean(r.get("pct_above_ma30")),
                     _clean(r.get("new_30d_highs")), _clean(r.get("new_30d_lows")),
                     _clean(r.get("breadth_score"))))
    for r in sectors.itertuples():
        rows.append((r.sector, pd.Timestamp(r.date).date(), int(r.n_comparable),
                     _clean(r.pct_up), _clean(r.pct_down), None,
                     _clean(r.pct_above_ma30), _clean(r.new_30d_highs),
                     _clean(r.new_30d_lows), None))
    with conn.cursor() as cur:
        cur.execute("TRUNCATE breadth_daily")
        cur.executemany(
            """INSERT INTO breadth_daily (scope, date, n_comparable, pct_up, pct_down,
                   pct_unchanged, pct_above_ma30, new_30d_highs, new_30d_lows, breadth_score)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (scope, date) DO NOTHING""", rows)
    return len(rows)


def per_day_median(rows: pd.DataFrame, column: str, n_days: int) -> pd.Series:
    """Median per item over all `n_days` days of the window.

    There is no row for a day on which an item did not trade, but it is a day,
    and it counts as zero, as it does in the index engine. Without it an item
    that sells once a month looks as liquid as one that sells that much daily.
    """
    def median(values: pd.Series) -> float:
        zeros = np.zeros(max(n_days - values.notna().sum(), 0))
        return float(np.median(np.concatenate([values.dropna().to_numpy(dtype="float64"), zeros])))

    if rows.empty:
        return pd.Series(dtype="float64")
    return rows.groupby("item_id")[column].apply(median)


def write_item_snapshot(conn: psycopg.Connection, ds: Datasets,
                        ge500: PublishedIndex) -> int:
    stats = ds.stats
    latest = stats["date"].max()
    today = stats[stats["date"] == latest].set_index("item_id")

    window = stats[stats["date"] >= latest - pd.Timedelta(days=89)]
    # Volume baselines never mix source panels (ge500/source_panels.py): a
    # RuneLite-era median under a Jagex-era day made hundreds of items look like
    # 3x "unusual volume" after the 2026-09-30 switch. The ratio is published
    # only when the baseline comes from the same panel as the day it judges.
    keep, vol_panel, ratio_ok = baseline_days(window["date"], latest, SNAPSHOT_PANEL_MIN_DAYS)
    vol_window = window[window["date"].isin(keep)]
    med_tv = per_day_median(vol_window, "traded_value", len(keep))
    med_vol = per_day_median(vol_window, "total_volume", len(keep))

    sectors = ds.sectors.set_index("item_id")
    weights = (ge500.recent.target_weights[max(ge500.recent.target_weights)]
               if ge500.recent and ge500.recent.target_weights else pd.Series(dtype=float))
    ranks = {item: rank for rank, item in enumerate(
        weights.sort_values(ascending=False).index, start=1)}

    with conn.cursor() as cur:
        cur.execute("SELECT item_id, reason FROM index_exclusions")
        exclusions = dict(cur.fetchall())
        cur.execute("SELECT item_id, name FROM items")
        names = dict(cur.fetchall())

    # liquidity tiers from the observed distribution of median traded value
    trading = med_tv[med_tv > 0]
    edges = {label: float(trading.quantile(q)) for label, q in
             [("extremely_liquid", 0.95), ("liquid", 0.75),
              ("moderately_traded", 0.50), ("thinly_traded", 0.25)]}

    def tier_of(value: float | None) -> str | None:
        if value is None or not np.isfinite(value):
            return "no_trades"
        for label in ("extremely_liquid", "liquid", "moderately_traded", "thinly_traded"):
            if value >= edges[label]:
                return label
        return "marginal"

    rows = []
    for item_id, name in names.items():
        row = today.loc[item_id] if item_id in today.index else None
        mt = _clean(med_tv.get(item_id))
        mv = med_vol.get(item_id)
        vol_today = None if row is None else _clean(row.get("total_volume"))
        rows.append((
            int(item_id), latest.date(), name, slugify(name),
            sectors["sector"].get(item_id), sectors["subindustry"].get(item_id),
            None if row is None else _clean(row.get("representative_price")),
            None if row is None else _clean(row.get("return_1d")),
            None if row is None else _clean(row.get("return_7d")),
            None if row is None else _clean(row.get("return_30d")),
            None if row is None else _clean(row.get("total_volume")),
            None if row is None else _clean(row.get("traded_value")),
            mt,
            None if row is None else _clean(row.get("volatility_30d")),
            None if row is None else _clean(row.get("high_30d")),
            None if row is None else _clean(row.get("low_30d")),
            None if row is None else _clean(row.get("moving_average_7d")),
            None if row is None else _clean(row.get("moving_average_30d")),
            bool(item_id in weights.index),
            _clean(weights.get(item_id)), ranks.get(item_id),
            exclusions.get(item_id), tier_of(mt),
            None if (vol_today is None or not mv or not ratio_ok)
            else round(float(vol_today) / float(mv), 3),
            vol_panel,
        ))
    with conn.cursor() as cur:
        cur.execute("TRUNCATE item_daily_snapshot")
        cur.executemany(
            """INSERT INTO item_daily_snapshot (item_id, date, name, slug, sector,
                   subindustry, price, ret_1d, ret_7d, ret_30d, total_volume,
                   traded_value, median_tv_90d, volatility_30d, high_30d, low_30d,
                   ma_7d, ma_30d, in_ge500, ge500_weight, ge500_rank,
                   excluded_reason, liquidity_tier, volume_ratio_30d, volume_panel)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                       %s,%s,%s,%s,%s,%s,%s)""", rows)
    return len(rows)


def drop_other_indices(conn: psycopg.Connection, codes: list[str]) -> list[str]:
    """Remove published indices that this run did not build, with their values and constituents.

    A sector that no longer has enough items would otherwise stay on the site for good, with its last level shown as
    today's. Everything here is rebuilt from the collected data, so it comes back as soon as it qualifies again."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM indices WHERE code <> ALL(%s) RETURNING code", (codes,))
        return sorted(r[0] for r in cur.fetchall())


def write_macro(conn: psycopg.Connection, ds: Datasets) -> int:
    """Old School Bond price, plus trading activity and realized volatility."""
    with conn.cursor() as cur:
        cur.execute("SELECT item_id FROM items WHERE name = 'Old school bond'")
        row = cur.fetchone()
    rows: list[tuple] = []

    if row:
        bond_id = row[0]
        wg = pd.read_sql(
            "SELECT date, price FROM daily_prices_weirdgloop WHERE item_id = %(i)s ORDER BY date",
            conn, params={"i": bond_id})
        # Weirdgloop is a second source loaded by backfill, never something the
        # collector observed, so its rows are RECONSTRUCTED whatever their date.
        for r in wg.itertuples():
            rows.append(("BOND_GP", pd.Timestamp(r.date).date(), float(r.price),
                         "RECONSTRUCTED", "weirdgloop", None))

    # Trading activity is a volume total, so its 7-day mean runs WITHIN a source
    # panel and restarts at a change (the changeover day itself is skipped).
    # Values from different panels measure different populations of trades.
    # A day on which nothing was collected is missing, not a day with no trade.
    daily = ds.wiki_tv.sum(axis=1, min_count=1)
    activity = panel_rolling_mean(daily, window=7, min_periods=4)
    panels = dict(zip(daily.index, day_panels(daily.index)))
    labels = {date: ds.provenance_of(date, ds.wiki_start) for date in daily.index}
    for date, value in activity.items():
        # A mean is only observed when every day in it was
        week = [d for d in daily.loc[date - pd.Timedelta(days=6):date].dropna().index if panels[d] == panels[date]]
        tier, source = next((labels[d] for d in week if labels[d][0] != "OBSERVED"), labels[date])
        rows.append(("ACTIVITY_GP_7D", date.date(), float(value), tier, source, panels[date]))

    with conn.cursor() as cur:
        cur.execute("TRUNCATE macro_series")
        cur.executemany(
            """INSERT INTO macro_series (code, date, value, provenance, source, panel)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (code, date) DO NOTHING""", rows)
    return len(rows)


def write_source_panels(conn: psycopg.Connection) -> int:
    """Read model of ge500/source_panels.py for the web layer."""
    rows = panel_rows()
    with conn.cursor() as cur:
        cur.execute("TRUNCATE source_panels")
        cur.executemany(
            """INSERT INTO source_panels (code, label, starts_at, ends_at, description)
               VALUES (%s,%s,%s,%s,%s)""", rows)
    return len(rows)
