"""Methodology-lab orchestrator: produces every artifact under
output/methodology_lab/ from the real database."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg

from ge500.analytics import anomaly, longrun, sources
from ge500.analytics import data as adata
from ge500.analytics.breadth import compute_breadth
from ge500.analytics.events import event_candidates
from ge500.analytics.index_engine import (
    IndexConfig, recommended_config, simulate, summarize, top10_return_share,
)
from ge500.analytics.sector_index import (
    run_sector_indices, sector_breadth, sector_weight_and_contribution,
)
from ge500.config import PROJECT_ROOT
from ge500.sectors.classify import load_sectors
from ge500.sectors.exclusions import excluded_ids
from ge500.sectors.taxonomy import SECTORS, TAXONOMY_VERSION
from ge500.source_panels import baseline_days

log = logging.getLogger(__name__)
OUT = PROJECT_ROOT / "output" / "methodology_lab"
DOCS = PROJECT_ROOT / "docs"


def _save(fig, name):
    import matplotlib.pyplot as plt
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=110)
    plt.close(fig)


def run(conn: psycopg.Connection) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    OUT.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {}

    # ---------------------------------------------------------------- sectors
    sectors = load_sectors(conn)
    excluded = excluded_ids(conn)
    stats = adata.load_stats(conn)
    stats["date"] = pd.to_datetime(stats["date"])

    recent = stats[stats["date"] >= stats["date"].max() - pd.Timedelta(days=89)]
    days, _panel, _same = baseline_days(recent["date"], recent["date"].max(), 30)   # one source's volumes only
    med_tv = recent[recent["date"].isin(days)].groupby("item_id")["traded_value"].median()
    tax = sectors.merge(med_tv.rename("median_traded_value_90d"),
                        left_on="item_id", right_index=True, how="left")
    tax["excluded_from_index"] = tax["item_id"].isin(excluded)
    tax.sort_values("median_traded_value_90d", ascending=False).to_csv(
        OUT / "sector_taxonomy.csv", index=False)

    ranked = tax[~tax["excluded_from_index"]].nlargest(750, "median_traded_value_90d")
    ambiguity = pd.concat([
        ranked[ranked["review_status"] == "ambiguous"],
        ranked[ranked["classification_method"] == "fallback"],
        ranked[ranked["classification_confidence"] < 0.8],
    ]).drop_duplicates("item_id")
    ambiguity.to_csv(OUT / "sector_ambiguity_report.csv", index=False)
    report["ambiguous_in_top750"] = len(ambiguity)
    report["fallback_in_top750"] = int((ranked["classification_method"] == "fallback").sum())
    report["reviewed_items"] = int((sectors["review_status"] != "unreviewed").sum())

    # ------------------------------------------------------- GE500 on wiki data
    price = adata.wide(stats, "representative_price").astype(float)
    tv = adata.wide(stats, "traded_value").astype(float)
    units = adata.wide(stats, "total_volume").astype(float)
    keep = [c for c in price.columns if c not in excluded]
    price, tv, units = price[keep], tv[keep], units[keep]
    first_obs = price.notna().idxmax().where(price.notna().any())

    counts = price.notna().sum(axis=1)
    floor = counts.rolling(90, min_periods=90).quantile(0.10)
    thresh = max(300.0, 0.5 * float(counts.rolling(90, min_periods=90).median().max()))
    wiki_start = (floor >= thresh).idxmax()
    log.info("wiki-data simulation start: %s", wiki_start.date())

    cfg = recommended_config()
    ge500 = simulate(cfg, price, tv, unit_volume=units, first_obs=first_obs, start=wiki_start,
                     volume_panels=True)
    report["ge500_wiki"] = summarize(ge500)

    sec_table, weight_by_sector, contrib_by_sector = sector_weight_and_contribution(
        ge500, sectors)

    # ------------------------------------------------------------ sector indices
    sec_results, sec_summary = run_sector_indices(
        cfg, price, tv, units, sectors, first_obs, wiki_start)
    sec_summary = sec_summary.merge(sec_table, on="sector", how="outer")
    if sec_results:
        sec_vals = pd.DataFrame({k: v.values for k, v in sec_results.items()})
        corr = sec_vals.pct_change().corr().round(3)
        corr.to_csv(OUT / "sector_correlations.csv")
        ge_ret = ge500.values.pct_change()
        sec_summary["corr_to_ge500"] = sec_summary["sector"].map(
            {k: round(float(v.values.pct_change().corr(ge_ret)), 3)
             for k, v in sec_results.items()})
        sec_vals.round(3).to_csv(OUT / "sector_daily_values.csv", index_label="date")
    else:
        corr = pd.DataFrame()
    sec_summary.to_csv(OUT / "sector_summary.csv", index=False)
    report["sector_summary"] = sec_summary
    report["sector_correlations"] = corr

    # ------------------------------------------------------------ source policy
    vol_cov = sources.volume_coverage_by_year(conn)
    overall_cmp, bucket_cmp = sources.overlap_comparison(conn)
    churn = sources.universe_churn(conn)
    vol_cov.to_csv(OUT / "weirdgloop_volume_coverage.csv", index=False)
    pd.concat([overall_cmp.assign(dimension="overall", bucket="all")
               .rename(columns={"metric": "stat", "value": "val"}),
               bucket_cmp.assign(stat="", val=np.nan)],
              ignore_index=True).to_csv(OUT / "historical_source_comparison.csv", index=False)
    churn.to_csv(OUT / "universe_churn.csv", index=False)
    report["volume_coverage"] = vol_cov
    report["source_overall"] = overall_cmp
    report["source_buckets"] = bucket_cmp
    report["churn"] = churn

    # ------------------------------------------------------------- long-run test
    tv_start = longrun.longrun_start_date(conn)
    report["tv_start"] = tv_start
    lr_price, lr_tv, lr_units = longrun.load_matrices(conn, exclude=excluded)
    lr_first = lr_price.notna().idxmax().where(lr_price.notna().any())
    sim_start = max(tv_start + pd.Timedelta(days=90), lr_price.index[0] + pd.Timedelta(days=90))

    variants = {
        "recommended_cap2pct": cfg,
        "cap_1pct": replace(cfg, name="cap_1pct", cap=0.01),
        "cap_2.5pct": replace(cfg, name="cap_2.5pct", cap=0.025),
        "cap_5pct": replace(cfg, name="cap_5pct", cap=0.05),
        "uncapped": replace(cfg, name="uncapped", weighting="traded_value", cap=None),
        "equal_weight": replace(cfg, name="equal_weight", weighting="equal", cap=None),
        "sqrt_tv": replace(cfg, name="sqrt_tv", weighting="sqrt_tv", cap=None),
        "log_tv": replace(cfg, name="log_tv", weighting="log_tv", cap=None),
        "n_250": replace(cfg, name="n_250", universe_size=250),
        "n_750": replace(cfg, name="n_750", universe_size=750),
        "n_1000": replace(cfg, name="n_1000", universe_size=1000),
        "rebalance_M": replace(cfg, name="rebalance_M", rebalance="M"),
        "rebalance_S": replace(cfg, name="rebalance_S", rebalance="S"),
        "no_buffer": replace(cfg, name="no_buffer", buffer=0.0),
    }
    lr_results, lr_rows, yearly = {}, [], []
    for key, vcfg in variants.items():
        try:
            res = simulate(vcfg, lr_price, lr_tv, unit_volume=lr_units,
                           first_obs=lr_first, start=sim_start, volume_gaps_unknown=True)
        except ValueError as exc:
            log.warning("long-run %s skipped: %s", key, exc)
            continue
        lr_results[key] = res
        row = summarize(res)
        row["name"] = key
        row["top10_return_share"] = round(top10_return_share(res), 4)
        lr_rows.append(row)
        y = longrun.annual_metrics(res.values, res.weights, res.turnover)
        y.insert(0, "candidate", key)
        yearly.append(y)
        log.info("long-run %-18s final=%9.2f vol=%.3f maxDD=%.3f effN=%.0f",
                 key, row["final_value"], row["ann_volatility"],
                 row["max_drawdown"], row["avg_effective_n"])

    lr_summary = pd.DataFrame(lr_rows).set_index("name")
    lr_summary.to_csv(OUT / "longrun_candidate_summary.csv")
    yearly_df = pd.concat(yearly, ignore_index=True)
    yearly_df.to_csv(OUT / "longrun_yearly_results.csv", index=False)
    pd.DataFrame({k: v.values for k, v in lr_results.items()}).round(3).to_csv(
        OUT / "longrun_daily_values.csv", index_label="date")
    report["longrun_summary"] = lr_summary
    report["longrun_yearly"] = yearly_df

    # cross-source validation over the overlap window
    ref = lr_results["recommended_cap2pct"]
    overlap = ge500.values.index.intersection(ref.values.index)
    if len(overlap) > 30:
        a = ge500.values.loc[overlap].pct_change()
        b = ref.values.loc[overlap].pct_change()
        report["cross_source_corr"] = round(float(a.corr(b)), 4)
        report["cross_source_days"] = len(overlap)

    # ------------------------------------------------------------------ anomaly
    moves = anomaly.find_large_moves(stats[~stats["item_id"].isin(excluded)], sectors)
    move_summary = anomaly.summarize_moves(moves)
    move_summary.to_csv(OUT / "anomaly_analysis.csv", index=False)
    policy_scores = anomaly.evaluate_policies(price, units, moves)
    policy_scores.to_csv(OUT / "anomaly_policy_comparison.csv", index=False)
    moves.nlargest(200, "return_1d").to_csv(OUT / "anomaly_examples.csv", index=False)
    report["move_summary"] = move_summary
    report["policy_scores"] = policy_scores

    # index-level effect of each policy, holding everything else fixed
    pol_rows = []
    for pname in anomaly.POLICIES:
        pcfg = replace(cfg, name=f"pol_{pname}", valuation_policy=pname)
        try:
            pres = simulate(pcfg, price, tv, unit_volume=units,
                            first_obs=first_obs, start=wiki_start, volume_panels=True)
        except (ValueError, KeyError) as exc:
            log.warning("policy %s not simulable: %s", pname, exc)
            continue
        s = summarize(pres)
        pol_rows.append({"policy": pname, "final_value": s["final_value"],
                         "ann_volatility": s["ann_volatility"],
                         "max_drawdown": s["max_drawdown"],
                         "max_daily_move": round(float(pres.values.pct_change().abs().max()), 4)})
    policy_index = pd.DataFrame(pol_rows)
    policy_index.to_csv(OUT / "anomaly_policy_index_effect.csv", index=False)
    report["policy_index"] = policy_index

    # ------------------------------------------------------------------ breadth
    eligible = set(ge500.weights.columns)
    breadth = compute_breadth(stats, eligible)
    breadth.round(4).to_csv(OUT / "breadth_history.csv", index_label="date")
    sb = sector_breadth(stats, sectors, eligible)
    sb.round(4).to_csv(OUT / "sector_breadth_history.csv", index=False)

    idx_ret = ge500.values.pct_change()
    b = breadth.reindex(ge500.values.index)
    div = pd.DataFrame({"index_return": idx_ret, "pct_up": b["pct_up"]}).dropna()
    div["divergence"] = div["index_return"].apply(np.sign) * (div["pct_up"] - 0.5)
    div.sort_values("divergence").head(25).round(4).to_csv(
        OUT / "breadth_divergences.csv", index_label="date")
    report["breadth"] = breadth
    report["divergences"] = div.sort_values("divergence").head(10)

    # ------------------------------------------------------------------- events
    lr_breadth_eligible = set(ref.weights.columns)
    ev = event_candidates(ref.values, breadth.reindex(ref.values.index),
                          lr_tv, lr_price,
                          sector_values={k: v.values for k, v in sec_results.items()} or None)
    ev.to_csv(OUT / "historical_event_candidates.csv", index=False)
    report["events"] = ev

    # -------------------------------------------------------------------- charts
    if sec_results:
        fig, ax = plt.subplots(figsize=(12, 6))
        for k, v in sec_results.items():
            v.values.plot(ax=ax, lw=1, label=k)
        ax.set_title("Sector indices (base 1000, wiki data)"); ax.legend(fontsize=7, ncol=3)
        _save(fig, "sector_history.png")

        fig, ax = plt.subplots(figsize=(12, 5))
        weight_by_sector.plot.area(ax=ax, lw=0)
        ax.set_title("GE500 weight by sector"); ax.legend(fontsize=6, ncol=4)
        _save(fig, "sector_weights.png")

        fig, ax = plt.subplots(figsize=(9, 7))
        im = ax.imshow(corr.values, cmap="RdBu_r", vmin=-1, vmax=1)
        ax.set_xticks(range(len(corr))); ax.set_xticklabels(corr.columns, rotation=90, fontsize=7)
        ax.set_yticks(range(len(corr))); ax.set_yticklabels(corr.index, fontsize=7)
        for i in range(len(corr)):
            for j in range(len(corr)):
                ax.text(j, i, f"{corr.values[i, j]:.2f}", ha="center", va="center", fontsize=6)
        fig.colorbar(im); ax.set_title("Sector daily-return correlations")
        _save(fig, "sector_correlations.png")

    fig, ax = plt.subplots(figsize=(12, 6))
    for k, v in lr_results.items():
        v.values.plot(ax=ax, lw=1, label=k)
    ax.axvline(tv_start, color="k", ls="--", lw=1)
    ax.set_title(f"Long-run candidates (RECONSTRUCTED from {tv_start.date()}, base 1000)")
    ax.legend(fontsize=7, ncol=3); _save(fig, "longrun_ge500.png")

    fig, ax = plt.subplots(figsize=(12, 5))
    for k, v in lr_results.items():
        (v.values / v.values.cummax() - 1).plot(ax=ax, lw=1, label=k)
    ax.set_title("Long-run drawdowns"); ax.legend(fontsize=7, ncol=3)
    _save(fig, "longrun_drawdown.png")

    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    for k in ["recommended_cap2pct", "uncapped", "equal_weight"]:
        if k in lr_results:
            w = lr_results[k].weights
            w.apply(lambda r: r.nlargest(10).sum(), axis=1).plot(ax=axes[0], lw=1, label=k)
            (1.0 / (w ** 2).sum(axis=1)).plot(ax=axes[1], lw=1, label=k)
    axes[0].set_title("Top-10 weight over time"); axes[0].legend(fontsize=7)
    axes[1].set_title("Effective number of constituents"); axes[1].legend(fontsize=7)
    _save(fig, "historical_concentration.png")

    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    ge500.values.plot(ax=axes[0], lw=1.2); axes[0].set_title("GE500 (wiki data)")
    b2 = breadth.reindex(ge500.values.index)
    b2["pct_up"].rolling(7).mean().plot(ax=axes[1], lw=1, label="% advancing (7d avg)")
    b2["pct_above_ma30"].plot(ax=axes[1], lw=1, alpha=0.7, label="% above 30d MA")
    axes[1].axhline(0.5, color="grey", lw=0.5); axes[1].legend(fontsize=8)
    axes[1].set_title("Breadth")
    _save(fig, "breadth_vs_index.png")

    if not moves.empty:
        ex = moves.nlargest(6, "return_1d")
        fig, axes = plt.subplots(2, 3, figsize=(14, 7))
        for ax, r in zip(axes.ravel(), ex.itertuples()):
            s = stats[(stats["item_id"] == r.item_id)]
            s = s[(s["date"] >= pd.Timestamp(r.date) - pd.Timedelta(days=20))
                  & (s["date"] <= pd.Timestamp(r.date) + pd.Timedelta(days=20))]
            ax.plot(s["date"], s["representative_price"], lw=1)
            ax.axvline(pd.Timestamp(r.date), color="r", ls="--", lw=1)
            nm = sectors.set_index("item_id")["name"].get(r.item_id, r.item_id)
            ax.set_title(f"{nm}\n{r.classification} {r.return_1d:+.0%}", fontsize=8)
            ax.tick_params(labelsize=6, rotation=30)
        fig.suptitle("Largest classified moves (raw prices, never modified)")
        _save(fig, "anomaly_examples.png")

    _write_report(conn, report)
    _write_methodology(report)
    log.info("methodology lab artifacts written to %s", OUT)
    return report


def _write_report(conn, r: dict) -> None:
    now = datetime.now(timezone.utc)
    md = [
        "# GE500 Methodology Lab report",
        f"\nGenerated {now:%Y-%m-%d %H:%M}Z by `python -m ge500 methodology run`. "
        "Every number is computed from the local database; nothing is hand-entered.",
        f"\nTaxonomy version: `{TAXONOMY_VERSION}` with {len(SECTORS)} sectors.",
        "\n## 1. Sector taxonomy\n",
        r["sector_summary"].to_markdown(index=False),
        f"\nItems reviewed by hand: {r['reviewed_items']}. "
        f"Ambiguous or low-confidence labels inside the top 750 by traded value: "
        f"{r['ambiguous_in_top750']}. Unmatched (fallback) labels in the top 750: "
        f"{r['fallback_in_top750']}.",
        "\n## 2. Sector correlations (daily returns)\n",
        r["sector_correlations"].to_markdown() if len(r["sector_correlations"]) else "_none_",
        "\n## 3. Source policy: Wiki vs Weirdgloop\n",
        "Weirdgloop volume coverage by year — this is what decides how far back the "
        "traded-value methodology can honestly be reconstructed:\n",
        r["volume_coverage"].to_markdown(index=False),
        "\nPrice agreement on overlapping item-days:\n",
        r["source_overall"].to_markdown(index=False),
        "\nAgreement by year, liquidity and day type:\n",
        r["source_buckets"].to_markdown(index=False),
        "\nSurvivorship floor estimate:\n",
        r["churn"].to_markdown(index=False),
    ]
    if "cross_source_corr" in r:
        md.append(
            f"\n**Cross-source validation:** over {r['cross_source_days']} overlapping days "
            f"the same methodology run on wiki data and on Weirdgloop data has a daily-return "
            f"correlation of {r['cross_source_corr']}.")
    md += [
        "\n## 4. Long-run stress test\n",
        f"Reconstructible from {r['tv_start'].date()} (volume coverage bar).\n",
        r["longrun_summary"].to_markdown(),
        "\n### By calendar year\n",
        r["longrun_yearly"].to_markdown(index=False),
        "\n## 5. Anomalous prices\n",
        r["move_summary"].to_markdown(index=False),
        "\n### Valuation policy comparison (item level)\n",
        "`genuine_moves_admitted` / `bad_moves_admitted` are the median fraction of a "
        "classified move that the policy lets into the index valuation over the event day "
        "plus two days. Higher is better for genuine, lower is better for bad.\n",
        r["policy_scores"].to_markdown(index=False),
        "\n### Valuation policy effect on the index\n",
        r["policy_index"].to_markdown(index=False),
        "\n## 6. Breadth divergences (index direction vs share of items advancing)\n",
        r["divergences"].to_markdown(),
        "\n## 7. Historical event candidates (dates only, no causes assigned)\n",
        r["events"].head(40).to_markdown(index=False),
    ]
    (OUT / "methodology_lab_report.md").write_text("\n".join(str(x) for x in md),
                                                   encoding="utf-8")


def _write_methodology(r: dict) -> None:
    from ge500.analytics.methodology_doc import render
    (DOCS / "GE500_METHODOLOGY_DRAFT.md").write_text(render(r), encoding="utf-8")
