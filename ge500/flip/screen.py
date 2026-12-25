"""Live opportunity screen.

Joins three very different things and keeps them clearly separated:

  QUOTED    what the market shows right now (last instant-buy vs instant-sell)
  PERSISTENT  how often that margin has actually existed over the history
  BACKTESTED  what a simulated market maker would have earned

The gap between the first and the third is the whole point. An item can quote a
billion-gold margin and have earned nothing, because the quote is a stale print
nobody will trade against.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from ge500.flip.backtest import current_panel_only
from ge500.flip.tax import EXEMPT_NAMES, NOT_RESELLABLE, ge_tax, net_margin

log = logging.getLogger(__name__)

INT32_MAX = 2_147_483_647


def current_quotes(conn) -> pd.DataFrame:
    """Latest instant-buy / instant-sell observation per item, with staleness."""
    df = pd.read_sql(
        """SELECT DISTINCT ON (s.item_id)
                  s.item_id, i.name, i.buy_limit, i.members,
                  s.high_price, s.low_price, s.high_time, s.low_time, s.fetched_at
           FROM latest_price_snapshots s JOIN items i USING (item_id)
           ORDER BY s.item_id, s.fetched_at DESC""", conn)
    for col in ("high_price", "low_price", "buy_limit"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    now = pd.Timestamp.now(tz="UTC")
    df["buy_age_min"] = (now - pd.to_datetime(df["low_time"], utc=True)).dt.total_seconds() / 60
    df["sell_age_min"] = (now - pd.to_datetime(df["high_time"], utc=True)).dt.total_seconds() / 60
    df["exempt"] = df["name"].isin(EXEMPT_NAMES)

    df = df.dropna(subset=["high_price", "low_price", "buy_limit"])
    # A price at the 32-bit ceiling is an artefact, not a quote.
    df = df[(df["high_price"] > 0) & (df["low_price"] > 0)
            & (df["high_price"] < INT32_MAX - 1000)
            & (df["buy_limit"] > 0) & ~df["name"].isin(NOT_RESELLABLE)]

    df["quoted_margin"] = net_margin(df["low_price"], df["high_price"], df["exempt"])
    df["quoted_margin_pct"] = df["quoted_margin"] / df["low_price"]
    df["tax_per_unit"] = ge_tax(df["high_price"], df["exempt"])
    df["quoted_gp_per_limit"] = df["quoted_margin"] * df["buy_limit"]
    df["capital_for_limit"] = df["low_price"] * df["buy_limit"]
    return df


def persistence(conn, hours: int = 168) -> pd.DataFrame:
    """How reliably a positive margin has existed, from 5-minute bars.

    Falls back to hourly bars when the 5-minute table is still filling.
    """
    table, label = "price_observations_5m", "5m"
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM price_observations_5m")
        if cur.fetchone()[0] < 50_000:
            table, label = "price_observations_hourly", "1h"
    log.info("persistence computed from %s bars", label)

    df = pd.read_sql(
        f"""SELECT o.item_id, o.interval_start, o.avg_high_price AS hi, o.avg_low_price AS lo,
                   o.high_price_volume AS hv, o.low_price_volume AS lv, i.name
            FROM {table} o JOIN items i USING (item_id)
            WHERE o.interval_start > now() - (%(h)s || ' hours')::interval""",
        conn, params={"h": hours})
    df = current_panel_only(df, pd.Timedelta(minutes=5) if label == "5m" else pd.Timedelta(hours=1)).copy()
    for col in ("hi", "lo", "hv", "lv"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["exempt"] = df["name"].isin(EXEMPT_NAMES)
    df["margin"] = net_margin(df["lo"], df["hi"], df["exempt"])
    df["two_sided"] = df["hi"].notna() & df["lo"].notna() & (df["hv"] > 0) & (df["lv"] > 0)

    # A row exists only for an interval in which the item traded. So shares and volumes are over every interval the
    # collector has in this window, or an item that trades twice in two days would look like a busy one.
    intervals = max(df["interval_start"].nunique(), 1)
    g = df.groupby("item_id")
    out = pd.DataFrame({
        "bars": g.size(),
        "two_sided_share": g["two_sided"].sum() / intervals,
        "margin_positive_share": g["margin"].apply(lambda s: float((s.dropna() > 0).mean())
                                                   if s.notna().any() else 0.0),
        "median_margin": g["margin"].median(),
        "margin_p25": g["margin"].quantile(0.25),
        "volume_per_bar": (g["hv"].sum() + g["lv"].sum()) / intervals,
    }).reset_index()
    out["bar_minutes"] = 5 if label == "5m" else 60
    return out


def build(conn, backtest: pd.DataFrame | None = None, hours: int = 168) -> pd.DataFrame:
    """The screen: quoted vs persistent vs backtested, side by side."""
    quotes = current_quotes(conn)
    pers = persistence(conn, hours=hours)
    df = quotes.merge(pers, on="item_id", how="left")

    bars_per_4h = (4 * 60) / df["bar_minutes"].fillna(60)
    # units the market could actually give you inside one buy-limit window,
    # assuming you capture a tenth of observed flow
    df["flow_per_4h"] = df["volume_per_bar"].fillna(0) * bars_per_4h * 0.10
    df["fillable_units"] = np.minimum(df["buy_limit"], df["flow_per_4h"])
    df["realistic_gp_per_cycle"] = df["median_margin"].fillna(0) * df["fillable_units"]
    df["capital_realistic"] = df["low_price"] * df["fillable_units"]

    if backtest is not None and not backtest.empty:
        cols = ["item_id", "gp_per_hour", "realised_gp", "round_trips", "win_rate",
                "capital_required", "return_on_capital", "avg_hold_bars"]
        df = df.merge(backtest[cols], on="item_id", how="left")
    else:
        for col in ("gp_per_hour", "realised_gp", "round_trips", "win_rate",
                    "capital_required", "return_on_capital", "avg_hold_bars"):
            df[col] = np.nan

    # A quote is only a trade if the margin has actually persisted.
    df["tradeable"] = (
        (df["margin_positive_share"].fillna(0) >= 0.80)
        & (df["two_sided_share"].fillna(0) >= 0.50)
        & (df["median_margin"].fillna(-1) > 0)
        & (df["quoted_margin"] > 0)
        & (df["fillable_units"] >= 1)
    )
    df["quote_vs_reality"] = np.where(
        df["median_margin"].fillna(0) > 0,
        df["quoted_margin"] / df["median_margin"].replace(0, np.nan), np.nan)

    sort_col = "gp_per_hour" if df["gp_per_hour"].notna().any() else "realistic_gp_per_cycle"
    return df.sort_values(sort_col, ascending=False).reset_index(drop=True)


def trap_report(screen: pd.DataFrame, top_n: int = 20) -> pd.DataFrame:
    """Items whose quoted margin most overstates their persistent margin.

    This is the list a naive margin screen shows.
    """
    naive = screen.nlargest(top_n, "quoted_gp_per_limit")
    return naive.assign(
        verdict=np.where(naive["tradeable"], "tradeable", "TRAP"),
    )[["name", "low_price", "high_price", "quoted_margin", "quoted_gp_per_limit",
       "median_margin", "margin_positive_share", "two_sided_share",
       "quote_vs_reality", "verdict"]]
