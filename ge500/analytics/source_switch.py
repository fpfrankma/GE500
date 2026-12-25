"""Measure what the 2026-09-30 source switch did to the data.

Deterministic: the comparison of the two panels in docs/SOURCE_SWITCH_2026-09-30.md
comes from this module (`python -m ge500 source report`), re-runnable as the Jagex
panel grows. The note says where its other numbers come from.
All day boundaries are UTC.

Comparison windows: the last PRE_DAYS full RuneLite days before the switch vs
every full Jagex day since. Item-level statistics are medians over each window,
so a single noisy day cannot drive a conclusion.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg

from ge500.config import PROJECT_ROOT
from ge500.source_panels import JAGEX, PANELS, RUNELITE, day_panels

log = logging.getLogger(__name__)

OUT = PROJECT_ROOT / "output" / "source_switch"
PRE_DAYS = 28
MIN_PRE_DAYS, MIN_POST_DAYS = 20, 10
# Counted back from the switch, not from today, or the days before it would drop out one by one
LOADED_FROM = next(p.starts_at for p in PANELS if p.code == JAGEX) - timedelta(days=170)
LIQ_EDGES = [0, 1e6, 1e7, 1e8, 1e9, np.inf]
LIQ_LABELS = ["<1M", "1M-10M", "10M-100M", "100M-1B", ">1B"]


def load_daily(conn: psycopg.Connection) -> pd.DataFrame:
    df = pd.read_sql(
        """SELECT item_id, (interval_start AT TIME ZONE 'UTC')::date AS d,
                  avg_high_price AS h, avg_low_price AS l,
                  high_price_volume AS vh, low_price_volume AS vl
           FROM price_observations_daily
           WHERE interval_start >= %(from)s
             AND provenance IN ('observed', 'source_historical')""", conn, params={"from": LOADED_FROM})
    for c in ("h", "l"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["d"] = pd.to_datetime(df["d"])
    df["v"] = df["vh"] + df["vl"]
    hv = df["vh"].where(df["h"].notna(), 0)
    lv = df["vl"].where(df["l"].notna(), 0)
    df["p"] = (df["h"].fillna(0) * hv + df["l"].fillna(0) * lv) / (hv + lv).replace(0, np.nan)
    df["tv"] = (df["h"] * df["vh"]).fillna(0) + (df["l"] * df["vl"]).fillna(0)
    df["spread"] = (df["h"] - df["l"]) / ((df["h"] + df["l"]) / 2)
    df["buy_share"] = df["vh"] / df["v"].replace(0, np.nan)
    df["panel"] = day_panels(df["d"])
    return df


def windows(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    pre_days = sorted(df.loc[df["panel"] == RUNELITE, "d"].unique())[-PRE_DAYS:]
    pre = df[df["d"].isin(pre_days)]
    post = df[df["panel"] == JAGEX]
    return pre, post


def market_totals(pre: pd.DataFrame, post: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for name, w in (("runelite", pre), ("jagex", post)):
        daily = w.groupby("d").agg(units=("v", "sum"), traded_value=("tv", "sum"),
                                   items=("item_id", "nunique"))
        rows.append({"panel": name, "days": len(daily),
                     "first_day": daily.index.min().date(), "last_day": daily.index.max().date(),
                     "median_daily_units": float(daily["units"].median()),
                     "median_daily_traded_value": float(daily["traded_value"].median()),
                     "median_items_traded": float(daily["items"].median())})
    out = pd.DataFrame(rows)
    out["units_ratio_vs_runelite"] = out["median_daily_units"] / out["median_daily_units"].iloc[0]
    out["tv_ratio_vs_runelite"] = (out["median_daily_traded_value"]
                                   / out["median_daily_traded_value"].iloc[0])
    return out


def item_ratios(pre: pd.DataFrame, post: pd.DataFrame, names: pd.Series) -> pd.DataFrame:
    gp, go = pre.groupby("item_id"), post.groupby("item_id")
    agg = pd.DataFrame({
        "days_pre": gp["p"].count(), "days_post": go["p"].count(),
        "units_pre": gp["v"].median(), "units_post": go["v"].median(),
        "tv_pre": gp["tv"].median(), "tv_post": go["tv"].median(),
        "spread_pre": gp["spread"].median(), "spread_post": go["spread"].median(),
        "buy_share_pre": gp["buy_share"].median(), "buy_share_post": go["buy_share"].median(),
    }).dropna(subset=["units_pre", "units_post"])
    agg = agg[(agg["days_pre"] >= MIN_PRE_DAYS) & (agg["days_post"] >= MIN_POST_DAYS)
              & (agg["units_pre"] > 0)]
    agg["volume_ratio"] = agg["units_post"] / agg["units_pre"]
    agg["liquidity"] = pd.cut(agg["tv_pre"], LIQ_EDGES, labels=LIQ_LABELS)
    agg["name"] = names.reindex(agg.index)
    return agg


def by_liquidity(items: pd.DataFrame) -> pd.DataFrame:
    g = items.groupby("liquidity", observed=True)
    return pd.DataFrame({
        "items": g.size(),
        "volume_ratio_p10": g["volume_ratio"].quantile(0.10),
        "volume_ratio_median": g["volume_ratio"].median(),
        "volume_ratio_p90": g["volume_ratio"].quantile(0.90),
        "spread_median_runelite": g["spread_pre"].median(),
        "spread_median_jagex": g["spread_post"].median(),
        "buy_share_median_runelite": g["buy_share_pre"].median(),
        "buy_share_median_jagex": g["buy_share_post"].median(),
    }).reset_index()


def price_continuity(df: pd.DataFrame, liquid_ids, lag: int = 2) -> dict:
    """Cross-sectional median `lag`-day log return of liquid items for a window
    spanning the switch, ranked against every same-length window in the 90
    RuneLite days before it. A level shift in how prices are measured would show
    up as an outlying median."""
    wide = df[df["item_id"].isin(liquid_ids)].pivot(index="d", columns="item_id", values="p")
    wide = wide.reindex(pd.date_range(wide.index.min(), wide.index.max(), freq="D"))
    lr = np.log(wide / wide.shift(lag))
    xs_median = lr.median(axis=1, skipna=True)
    xs_abs = lr.abs().median(axis=1, skipna=True)
    panels = pd.Series(day_panels(xs_median.index), index=xs_median.index)
    last_runelite = panels[(panels == RUNELITE) & (panels.index < panels[panels == JAGEX].index.min())].index.max()
    across = last_runelite + pd.Timedelta(days=lag)        # last RuneLite day -> a Jagex day
    hist = xs_median[(panels == RUNELITE)].iloc[-90:].dropna()
    value = float(xs_median.loc[across])
    return {
        "lag_days": lag, "window_end": across.date(), "items": int(lr.loc[across].notna().sum()),
        "xs_median_log_return": value,
        "percentile_vs_prior_90d": float((hist < value).mean()),
        "prior_90d_p05": float(hist.quantile(0.05)), "prior_90d_p95": float(hist.quantile(0.95)),
        "xs_median_abs_move_across": float(xs_abs.loc[across]),
        "xs_median_abs_move_prior_90d": float(xs_abs[(panels == RUNELITE)].iloc[-90:].median()),
    }


def run(conn: psycopg.Connection, out_dir: Path = OUT) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    df = load_daily(conn)
    names = pd.read_sql("SELECT item_id, name FROM items", conn).set_index("item_id")["name"]
    pre, post = windows(df)
    if post.empty:
        raise ValueError("no full Jagex-panel days yet")
    totals = market_totals(pre, post)
    items = item_ratios(pre, post, names)
    liq = by_liquidity(items)
    continuity = price_continuity(df, items.index[items["tv_pre"] >= 1e7])
    liquid = items[items["tv_pre"] >= 1e8].sort_values("volume_ratio")

    totals.to_csv(out_dir / "market_totals.csv", index=False)
    items.sort_values("tv_pre", ascending=False).to_csv(out_dir / "item_volume_ratios.csv")
    liq.to_csv(out_dir / "by_liquidity.csv", index=False)
    pd.DataFrame([continuity]).to_csv(out_dir / "price_continuity.csv", index=False)

    q = items["volume_ratio"].quantile([0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95])
    return {
        "totals": totals, "by_liquidity": liq, "continuity": continuity,
        "volume_ratio_quantiles": q, "items_compared": len(items),
        "share_items_up": float((items["volume_ratio"] > 1).mean()),
        "liquid_top": liquid.tail(12)[["name", "volume_ratio", "units_pre", "units_post"]][::-1],
        "liquid_bottom": liquid.head(8)[["name", "volume_ratio", "units_pre", "units_post"]],
        "out_dir": out_dir,
    }


def format_summary(r: dict) -> str:
    t = r["totals"].set_index("panel")
    c = r["continuity"]
    q = r["volume_ratio_quantiles"]
    lines = [
        "Source switch 2026-09-30 (RuneLite sample -> Jagex all-client census)",
        "=" * 72,
        f"windows: RuneLite {t.loc['runelite','first_day']}..{t.loc['runelite','last_day']} "
        f"({int(t.loc['runelite','days'])} d) vs Jagex {t.loc['jagex','first_day']}.."
        f"{t.loc['jagex','last_day']} ({int(t.loc['jagex','days'])} d)",
        f"market median daily units x{t.loc['jagex','units_ratio_vs_runelite']:.2f}, "
        f"traded value x{t.loc['jagex','tv_ratio_vs_runelite']:.2f}, items traded "
        f"{t.loc['runelite','median_items_traded']:.0f} -> {t.loc['jagex','median_items_traded']:.0f}",
        f"per-item volume ratio ({r['items_compared']} items): "
        + ", ".join(f"p{int(k * 100)} {v:.2f}" for k, v in q.items())
        + f"; {r['share_items_up']:.0%} rose",
        f"price continuity: {c['lag_days']}-day window ending {c['window_end']}, "
        f"{c['items']} liquid items, xs-median log return {c['xs_median_log_return']:+.4f} "
        f"(prior 90d p5..p95 {c['prior_90d_p05']:+.4f}..{c['prior_90d_p95']:+.4f}; "
        f"{c['percentile_vs_prior_90d']:.0%} percentile)",
        "",
        "by liquidity (pre-switch median daily traded value):",
        r["by_liquidity"].round(3).to_string(index=False),
        "",
        "largest volume ratios, items >100M gp/day:",
        r["liquid_top"].round(2).to_string(),
        "",
        "smallest volume ratios, items >100M gp/day:",
        r["liquid_bottom"].round(2).to_string(),
        "",
        f"CSVs: {r['out_dir']}",
    ]
    return "\n".join(lines)
