"""Index-lab candidate comparison: runs the methodology grid against real
daily_price_stats, computes comparative metrics, stress tests, interesting
periods, charts, and the index_lab_report.md skeleton with real numbers."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from ge500.analytics import data as adata
from ge500.analytics.breadth import compute_breadth
from ge500.analytics.index_engine import (
    IndexConfig, IndexResult, simulate, summarize, top10_return_share,
)
from ge500.source_panels import day_panels, panel_rolling_mean, volume_window_mask

log = logging.getLogger(__name__)


def candidate_grid() -> list[IndexConfig]:
    base = dict(universe_size=500, rebalance="Q", buffer=0.2)
    grid: list[IndexConfig] = []
    # Stage 1: weighting schemes at a common shape
    for scheme in ["equal", "volume", "traded_value", "sqrt_tv", "log_tv", "liquidity"]:
        grid.append(IndexConfig(name=f"w_{scheme}", weighting=scheme, cap=None, **base))
    # Stage 2: cap levels on traded-value weighting
    for cap in [0.01, 0.02, 0.025, 0.05]:
        grid.append(IndexConfig(name=f"cap_{cap:g}", weighting="capped_tv", cap=cap, **base))
    # Stage 3: universe sizes (capped_tv 2%)
    for n in [100, 250, 500, 1000, None]:
        grid.append(IndexConfig(name=f"n_{n or 'all'}", weighting="capped_tv", cap=0.02,
                                universe_size=n, rebalance="Q", buffer=0.2))
    # Stage 4: rebalance frequency
    for freq in ["M", "Q", "S"]:
        grid.append(IndexConfig(name=f"reb_{freq}", weighting="capped_tv", cap=0.02,
                                universe_size=500, rebalance=freq, buffer=0.2))
    # Stage 5: buffer on/off (monthly, where churn hurts most)
    for buf in [0.0, 0.2]:
        grid.append(IndexConfig(name=f"buf_{buf:g}", weighting="capped_tv", cap=0.02,
                                universe_size=500, rebalance="M", buffer=buf))
    # Stage 6: ablations — what each data-quality guard contributes
    grid.append(IndexConfig(name="abl_no_volscreen", weighting="capped_tv", cap=0.02,
                            max_daily_vol=None, **base))
    grid.append(IndexConfig(name="abl_no_winsor", weighting="capped_tv", cap=0.02,
                            winsorize_daily=None, **base))
    grid.append(IndexConfig(name="abl_no_guards", weighting="capped_tv", cap=0.02,
                            max_daily_vol=None, winsorize_daily=None, **base))
    # deduplicate identical configs by parameters, keep first name
    seen, unique = set(), []
    for c in grid:
        key = (c.universe_size, c.weighting, c.cap, c.rebalance, c.buffer,
               c.max_daily_vol, c.winsorize_daily)
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique


class Lab:
    def __init__(self, stats: pd.DataFrame, out_dir: Path):
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.stats = stats
        self.price = adata.wide(stats, "representative_price").astype(float)
        self.tv = adata.wide(stats, "traded_value").astype(float)
        self.units = adata.wide(stats, "total_volume").astype(float)
        self.first_obs = self.price.notna().idxmax().where(self.price.notna().any())
        # Simulations start where the cross-section is actually populated:
        # first date whose trailing 90d median daily item count >= 1000.
        # (/timeseries serves each item's last 365 traded days, so a thin tail
        # of items stretches years back without being an indexable market.)
        # First date whose ENTIRE trailing 90d selection window is well covered
        # (p10 of daily item counts >= half the best sustained coverage) — a
        # start chosen on median coverage alone lets indices launch while most
        # items still fail the per-item coverage requirement, producing a
        # degenerate first basket and ~100% turnover at the second rebalance.
        counts = self.price.notna().sum(axis=1)
        sustained = counts.rolling(90, min_periods=90).median()
        threshold = max(300.0, 0.5 * float(sustained.max()))
        window_floor = counts.rolling(90, min_periods=90).quantile(0.10)
        ok = window_floor >= threshold
        self.start = ok.idxmax() if ok.any() else None
        if self.start is not None:
            log.info("simulation start (coverage-based, >=%d items): %s",
                     int(threshold), self.start.date())
        self.results: dict[str, IndexResult] = {}

    def run_grid(self, configs: list[IndexConfig]) -> pd.DataFrame:
        rows = []
        for cfg in configs:
            try:
                res = simulate(cfg, self.price, self.tv, unit_volume=self.units,
                               first_obs=self.first_obs, start=self.start,
                               volume_panels=True)
            except ValueError as exc:
                log.warning("skipping %s: %s", cfg.name, exc)
                continue
            self.results[cfg.name] = res
            row = summarize(res)
            row["top10_return_share"] = round(top10_return_share(res), 4)
            row["config"] = cfg.describe()
            rows.append(row)
            log.info("simulated %-16s final=%8.2f effN=%6.1f top10=%5.1f%%",
                     cfg.name, row["final_value"], row["avg_effective_n"],
                     100 * row["avg_top10_weight"])
        if not rows:
            raise RuntimeError("no candidate could be simulated — check data coverage")
        return pd.DataFrame(rows).set_index("name")

    # ---- stress tests ---------------------------------------------------------

    def shock_test(self, cfg: IndexConfig, magnitude: float, target: str) -> dict:
        """Re-simulate with one constituent's price shocked by `magnitude`
        (e.g. +5.0 = +500%) on a single mid-sample date; report the index
        impact on that date vs baseline."""
        base = self.results[cfg.name]
        shock_date = base.values.index[len(base.values) // 2]
        w = base.weights.loc[shock_date].dropna()
        item = w.idxmax() if target == "largest" else \
            (w - w.median()).abs().idxmin()  # closest to median weight
        shocked = self.price.copy()
        shocked.loc[shock_date:, item] = shocked.loc[shock_date:, item] * (1 + magnitude)
        res = simulate(cfg, shocked, self.tv, unit_volume=self.units,
                       first_obs=self.first_obs, start=self.start, volume_panels=True)
        base_ret = base.values.pct_change().loc[shock_date]
        shocked_ret = res.values.pct_change().loc[shock_date]
        return {
            "candidate": cfg.name, "target": target, "item_id": int(item),
            "item_weight": round(float(w[item]), 5),
            "shock": magnitude,
            "index_move_baseline": round(float(base_ret), 5),
            "index_move_shocked": round(float(shocked_ret), 5),
            "index_impact": round(float(shocked_ret - base_ret), 5),
        }

    def removal_test(self, cfg: IndexConfig, n_removed: int = 10) -> dict:
        """Remove the n highest-volume items from the dataset entirely and
        re-simulate; report divergence from baseline."""
        base = self.results[cfg.name]
        tv_now = self.tv.loc[volume_window_mask(self.tv.index, 30)]
        top = tv_now.fillna(0).median().nlargest(n_removed).index
        price = self.price.drop(columns=top)
        tv = self.tv.drop(columns=top)
        units = self.units.drop(columns=top)
        res = simulate(cfg, price, tv, unit_volume=units,
                       first_obs=self.first_obs.drop(top, errors="ignore"), start=self.start,
                       volume_panels=True)
        joined = pd.concat([base.values.rename("base"), res.values.rename("reduced")], axis=1).dropna()
        corr = joined["base"].pct_change().corr(joined["reduced"].pct_change())
        end_gap = joined["reduced"].iloc[-1] / joined["base"].iloc[-1] - 1
        return {
            "candidate": cfg.name, "removed_items": list(map(int, top)),
            "daily_return_correlation": round(float(corr), 4),
            "final_level_gap": round(float(end_gap), 4),
        }

    # ---- interesting periods --------------------------------------------------

    def interesting_periods(self, reference: str) -> pd.DataFrame:
        v = self.results[reference].values
        window = v.index  # only the simulated window: the sparse pre-coverage
        ret30 = v.pct_change(30)         # tail would fake spikes otherwise
        vol30 = v.pct_change().rolling(30).std() * np.sqrt(365)
        # Each day against the usual level of its own source: a change of source is no spike.
        activity = panel_rolling_mean(self.tv.sum(axis=1), 7, 4)
        activity = (activity / activity.groupby(day_panels(activity.index)).transform("median")).reindex(window)
        # clip item returns at +/-50% so dead-item manipulation prints don't
        # own the dispersion series (same guard the index valuation uses)
        dispersion = (self.price.pct_change().clip(-0.5, 0.5).std(axis=1)
                      .rolling(7, min_periods=4).mean().reindex(window))

        def peaks(series: pd.Series, label: str, top: int = 3, ascending=False) -> list[dict]:
            s = series.dropna().sort_values(ascending=ascending)
            picked, out = [], []
            for date, value in s.items():
                if any(abs((date - p).days) < 21 for p in picked):
                    continue  # de-cluster: one event per 3 weeks
                picked.append(date)
                out.append({"kind": label, "date": date.date(), "value": round(float(value), 4)})
                if len(out) == top:
                    break
            return out

        rows = (
            peaks(ret30, "rally_30d")
            + peaks(ret30, "drawdown_30d", ascending=True)
            + peaks(vol30, "volatility_spike")
            + peaks(activity, "volume_spike")
            + peaks(dispersion, "dispersion_spike")
        )
        return pd.DataFrame(rows)

    # ---- charts ---------------------------------------------------------------

    def charts(self, summary: pd.DataFrame, breadth: pd.DataFrame, reference: str) -> None:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        def save(fig, name):
            fig.tight_layout()
            fig.savefig(self.out / name, dpi=110)
            plt.close(fig)

        fig, ax = plt.subplots(figsize=(11, 6))
        for name in summary.index:
            self.results[name].values.plot(ax=ax, label=name, lw=1)
        ax.set_title("Candidate index histories (base 1000)")
        ax.legend(fontsize=7, ncol=3)
        save(fig, "01_candidate_histories.png")

        fig, ax = plt.subplots(figsize=(11, 5))
        for name in summary.index:
            v = self.results[name].values
            (v / v.cummax() - 1).plot(ax=ax, label=name, lw=1)
        ax.set_title("Candidate drawdowns")
        ax.legend(fontsize=7, ncol=3)
        save(fig, "02_candidate_drawdowns.png")

        fig, ax = plt.subplots(figsize=(11, 5))
        for name in summary.index:
            w = self.results[name].weights
            w.apply(lambda r: r.nlargest(10).sum(), axis=1).plot(ax=ax, label=name, lw=1)
        ax.set_title("Top-10 weight concentration over time")
        ax.legend(fontsize=7, ncol=3)
        save(fig, "03_concentration.png")

        fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
        breadth["breadth_score"].plot(ax=axes[0], title="Breadth score (0-100)")
        axes[0].axhline(50, color="grey", lw=0.5)
        breadth[["new_30d_highs", "new_30d_lows"]].plot(ax=axes[1], title="New 30d highs/lows", lw=1)
        save(fig, "04_breadth.png")

        fig, ax = plt.subplots(figsize=(11, 5))
        v = self.results[reference].values
        (v.pct_change().rolling(30).std() * np.sqrt(365)).plot(
            ax=ax, title=f"Realized 30d volatility, annualized ({reference})")
        save(fig, "05_volatility.png")

        fig, ax = plt.subplots(figsize=(11, 5))
        (self.tv.sum(axis=1) / 1e9).rolling(7, min_periods=4).mean().plot(
            ax=ax, title="Total traded value, 7d avg (billions gp/day)")
        save(fig, "06_trading_activity.png")
