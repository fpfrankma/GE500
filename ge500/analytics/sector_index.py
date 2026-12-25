"""Sector indices, sector breadth and sector contribution to GE500.

Global GE500 rules are NOT forced wholesale onto every sector. Two of them have
to adapt or they silently break small sectors:

  cap        a 2% cap needs at least 50 constituents to be satisfiable. In a
             sector with 18 eligible items the engine would fall back to equal
             weight without saying so. Each sector therefore gets
                 cap = max(global_cap, MIN_CAP_HEADROOM / n_eligible)
             which is the tightest feasible cap for that sector, reported
             alongside the index so the difference is visible.

  universe   a sector index takes every eligible item in the sector rather than
             a fixed count; sector membership is already the selection.

Liquidity and price-formation screens are deliberately NOT relaxed: a sector
that cannot field enough liquid items should be reported as unpublishable
rather than published on thin data.
"""

from __future__ import annotations

import logging
from dataclasses import replace

import numpy as np
import pandas as pd

from ge500.analytics.breadth import in_basket
from ge500.analytics.index_engine import IndexConfig, IndexResult, simulate, summarize

log = logging.getLogger(__name__)

MIN_CAP_HEADROOM = 1.5      # cap must leave room for at least ~1.5 "full" weights
MIN_SECTOR_CONSTITUENTS = 8  # below this a sector index is not publishable


def sector_configs(base: IndexConfig, sectors: pd.DataFrame,
                   eligible_counts: dict[str, int]) -> dict[str, IndexConfig]:
    out = {}
    for sector, n in eligible_counts.items():
        if n < MIN_SECTOR_CONSTITUENTS:
            continue
        cap = None if base.cap is None else max(base.cap, MIN_CAP_HEADROOM / n)
        out[sector] = replace(base, name=f"sector:{sector}", universe_size=None,
                              cap=round(cap, 4) if cap else None)
    return out


def estimate_eligible_counts(price: pd.DataFrame, traded_value: pd.DataFrame,
                             sectors: pd.DataFrame, config: IndexConfig,
                             asof: pd.Timestamp) -> dict[str, int]:
    """How many items per sector clear the global screens as of `asof`."""
    window = slice(asof - pd.Timedelta(days=89), asof)
    tv = traded_value.loc[window].fillna(0.0).median()
    coverage = price.loc[window].notna().mean()
    vol = price.loc[window].pct_change().std()
    ok = ((tv >= config.min_median_tv) & (coverage >= config.min_trading_frac)
          & (vol.notna() & (vol <= (config.max_daily_vol or np.inf))))
    members = sectors.set_index("item_id")["sector"]
    eligible = ok[ok].index.to_series().map(members).dropna()
    return eligible.value_counts().to_dict()


def run_sector_indices(base: IndexConfig, price: pd.DataFrame,
                       traded_value: pd.DataFrame, unit_volume: pd.DataFrame,
                       sectors: pd.DataFrame, first_obs: pd.Series,
                       start: pd.Timestamp) -> tuple[dict[str, IndexResult], pd.DataFrame]:
    counts = estimate_eligible_counts(price, traded_value, sectors, base, start)
    configs = sector_configs(base, sectors, counts)
    members = sectors.set_index("item_id")["sector"]

    results, rows = {}, []
    for sector, cfg in configs.items():
        cols = [c for c in price.columns if members.get(c) == sector]
        if len(cols) < MIN_SECTOR_CONSTITUENTS:
            continue
        try:
            res = simulate(cfg, price[cols], traded_value[cols],
                           unit_volume=unit_volume[cols],
                           first_obs=first_obs.reindex(cols), start=start,
                           volume_panels=True)  # wiki daily stats
        except ValueError as exc:
            log.warning("sector %s not simulable: %s", sector, exc)
            rows.append({"sector": sector, "publishable": False, "reason": str(exc)[:80],
                         "eligible_items": counts.get(sector, 0)})
            continue
        results[sector] = res
        s = summarize(res)
        rows.append({
            "sector": sector, "publishable": True, "reason": "",
            "eligible_items": counts.get(sector, 0), "cap_used": cfg.cap,
            "final_value": s["final_value"], "cumulative_return": s["cumulative_return"],
            "ann_volatility": s["ann_volatility"], "max_drawdown": s["max_drawdown"],
            "avg_constituents": s["avg_constituents"],
            "avg_effective_n": s["avg_effective_n"],
            "avg_top1_weight": s["avg_top1_weight"],
            "avg_top5_weight": round(float(
                res.weights.apply(lambda r: r.nlargest(5).sum(), axis=1).mean()), 4),
            "avg_turnover": s["avg_turnover"],
        })
    for sector, n in counts.items():
        if n < MIN_SECTOR_CONSTITUENTS:
            rows.append({"sector": sector, "publishable": False,
                         "reason": f"only {n} eligible items (< {MIN_SECTOR_CONSTITUENTS})",
                         "eligible_items": n})
    return results, pd.DataFrame(rows)


def sector_weight_and_contribution(ge500: IndexResult, sectors: pd.DataFrame,
                                   price: pd.DataFrame) -> pd.DataFrame:
    """GE500 weight by sector and each sector's share of index movement."""
    members = sectors.set_index("item_id")["sector"]
    w = ge500.weights
    sec_of = pd.Series({c: members.get(c, "Unclassified") for c in w.columns})

    weight_by_sector = w.T.groupby(sec_of).sum().T
    item_ret = price.ffill()[w.columns].loc[w.index].pct_change()
    contrib = (w.shift(1) * item_ret)
    contrib_by_sector = contrib.T.groupby(sec_of).sum().T
    total_abs = contrib.abs().sum(axis=1).sum()

    rows = []
    for sector in weight_by_sector.columns:
        rows.append({
            "sector": sector,
            "avg_ge500_weight": round(float(weight_by_sector[sector].mean()), 4),
            "latest_ge500_weight": round(float(weight_by_sector[sector].iloc[-1]), 4),
            "constituents_latest": int((w.iloc[-1].notna() & (sec_of == sector)).sum()),
            "share_of_index_movement": round(float(
                contrib[sec_of[sec_of == sector].index].abs().sum(axis=1).sum() / total_abs), 4),
        })
    return (pd.DataFrame(rows).sort_values("avg_ge500_weight", ascending=False),
            weight_by_sector, contrib_by_sector)


def sector_breadth(stats: pd.DataFrame, sectors: pd.DataFrame,
                   eligible: set[int], members: pd.DataFrame | None = None) -> pd.DataFrame:
    """Advance/decline, %>MA30 and new highs/lows per sector per day, over that day's basket if `members` is given."""
    df = stats[stats["item_id"].isin(eligible)].copy()
    df["date"] = pd.to_datetime(df["date"])
    df["sector"] = df["item_id"].map(sectors.set_index("item_id")["sector"])
    df = df.dropna(subset=["sector"])

    price = df.pivot(index="date", columns="item_id", values="representative_price")
    price = price.reindex(pd.date_range(price.index.min(), price.index.max(), freq="D"))
    ma30 = df.pivot(index="date", columns="item_id",
                    values="moving_average_30d").reindex(price.index)
    hi30 = df.pivot(index="date", columns="item_id",
                    values="high_30d").reindex(price.index)
    lo30 = df.pivot(index="date", columns="item_id",
                    values="low_30d").reindex(price.index)
    ret = price / price.shift(1) - 1.0
    if members is not None:
        inside = in_basket(members, price)
        ret, price, ma30 = (x.where(inside) for x in (ret, price, ma30))

    sec_of = df.drop_duplicates("item_id").set_index("item_id")["sector"]
    out = []
    for sector, cols in sec_of.groupby(sec_of).groups.items():
        cols = [c for c in cols if c in ret.columns]
        r, m, h, l_ = ret[cols], ma30[cols], hi30[cols], lo30[cols]
        n = r.notna().sum(axis=1)
        frame = pd.DataFrame({
            "sector": sector,
            "n_comparable": n,
            "pct_up": (r > 1e-6).sum(axis=1) / n,
            "pct_down": (r < -1e-6).sum(axis=1) / n,
            "pct_above_ma30": ((price[cols] > m) & m.notna()).sum(axis=1)
                              / m.notna().sum(axis=1),
            "new_30d_highs": ((price[cols] >= h) & (price[cols] > h.shift(1))).sum(axis=1),
            "new_30d_lows": ((price[cols] <= l_) & (price[cols] < l_.shift(1))).sum(axis=1),
        })
        # sector cross-sections are smaller than the market's, but a handful of
        # items still cannot support a percentage
        out.append(frame[frame["n_comparable"] >= 10])
    return pd.concat(out).reset_index(names="date")
