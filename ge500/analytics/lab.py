"""Index-lab orchestrator: produces every output artifact under output/index_lab/."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import psycopg

from ge500.analytics import characterize as char
from ge500.analytics import data as adata
from ge500.analytics.breadth import compute_breadth
from ge500.analytics.compare import Lab, candidate_grid
from ge500.analytics.experiments import (
    cpi_series, realized_volatility, trading_activity_index,
)
from ge500.config import PROJECT_ROOT

log = logging.getLogger(__name__)
OUT_DIR = PROJECT_ROOT / "output" / "index_lab"


def _coverage_note(conn: psycopg.Connection) -> str:
    with conn.cursor() as cur:
        cur.execute(
            """SELECT provenance, count(*), count(DISTINCT item_id),
                      min(interval_start)::date, max(interval_start)::date
               FROM price_observations_daily GROUP BY provenance ORDER BY provenance""")
        lines = [
            f"  {p}: {n:,} rows, {items:,} items, {lo}..{hi}"
            for p, n, items, lo, hi in cur.fetchall()
        ]
    return "\n".join(lines)


def run_characterize(conn: psycopg.Connection, out: Path = OUT_DIR) -> pd.DataFrame:
    out.mkdir(parents=True, exist_ok=True)
    stats = adata.load_stats(conn, columns=[
        "representative_price", "traded_value", "total_volume",
        "volatility_30d", "source_quality"])
    observations = adata.load_daily_observations(conn)
    metrics = char.per_item_metrics(stats)
    metrics = char.add_spread(metrics, observations)
    tiers, bounds = char.assign_tiers(metrics)
    metrics["tier"] = tiers
    metrics["pathological"] = char.pathological(metrics)
    items = adata.load_items(conn).set_index("item_id")
    metrics = metrics.join(items["name"])
    metrics.to_csv(out / "market_characterization.csv")

    pct = char.percentile_table(metrics)
    pct.to_csv(out / "market_percentiles.csv")
    print("=== per-item metric percentiles (trailing 90d) ===")
    with pd.option_context("display.float_format", lambda v: f"{v:,.3f}"):
        print(pct[["1%", "5%", "25%", "50%", "75%", "90%", "95%", "99%"]])
    print("\n=== liquidity tier boundaries (median daily traded value, gp) ===")
    for label, cutoff in bounds.items():
        n = int((metrics["tier"] == label).sum())
        print(f"  {label:<18} >= {cutoff:>16,.0f} gp/day   ({n} items)")
    print(f"  no_trades          ({int((metrics['tier'] == 'no_trades').sum())} items)")
    print(f"\npathological/unsafe-to-index items: {int(metrics['pathological'].sum())}")
    return metrics


def run_compare(conn: psycopg.Connection, out: Path = OUT_DIR) -> None:
    out.mkdir(parents=True, exist_ok=True)
    stats = adata.load_stats(conn)
    lab = Lab(stats, out)
    configs = candidate_grid()
    summary = lab.run_grid(configs)

    daily = pd.DataFrame({name: res.values for name, res in lab.results.items()})
    daily.round(3).to_csv(out / "candidate_daily_values.csv", index_label="date")
    summary.to_csv(out / "candidate_summary.csv")

    # breadth over items that ever pass a minimal liquidity bar (>=1m gp median)
    metrics = char.per_item_metrics(stats)
    eligible = set(metrics[metrics["median_traded_value"] >= 1_000_000].index)
    breadth = compute_breadth(stats, eligible)
    breadth.round(4).to_csv(out / "breadth_history.csv", index_label="date")

    # stress tests on three economically distinct schemes
    stress_rows = []
    for cand in ["w_equal", "w_traded_value", "cap_0.02"]:
        if cand not in lab.results:
            continue
        cfg = next(c for c in configs if c.name == cand)
        stress_rows.append(lab.shock_test(cfg, 5.0, "largest"))
        stress_rows.append(lab.shock_test(cfg, 5.0, "median"))
        stress_rows.append(lab.shock_test(cfg, -0.8, "largest"))
        stress_rows.append(lab.removal_test(cfg))
    stress = pd.DataFrame(stress_rows)
    stress.to_csv(out / "stress_tests.csv", index=False)

    reference = "cap_0.02" if "cap_0.02" in lab.results else summary.index[0]
    periods = lab.interesting_periods(reference)
    periods.to_csv(out / "interesting_periods.csv", index=False)

    lab.charts(summary, breadth, reference)

    # experiments: macro measures + CPI (restricted to the simulated window)
    sim_window = lab.results[reference].values.index
    activity = trading_activity_index(lab.tv.loc[lab.tv.index.intersection(sim_window)])
    rvol = realized_volatility(lab.results[reference].values)
    items = adata.load_items(conn)
    cpi, cpi_shares, cpi_notes = cpi_series(stats, items)
    macro = pd.concat(
        [lab.results[reference].values.rename("ge500_capped_tv"),
         lab.results.get("w_equal").values.rename("ge500_equal_weight")
         if "w_equal" in lab.results else None,
         breadth["breadth_score"], activity, rvol, cpi.add_prefix("cpi_")],
        axis=1)
    macro.round(4).to_csv(out / "macro_experiments.csv", index_label="date")
    cpi_shares.to_csv(out / "cpi_item_shares.csv", index=False)

    _write_report(conn, out, summary, stress, periods, breadth, cpi, cpi_shares, cpi_notes,
                  reference)
    print(f"index lab artifacts written to {out}")
    print(summary[["final_value", "cumulative_return", "ann_volatility", "max_drawdown",
                   "avg_turnover", "avg_effective_n", "avg_top1_weight", "avg_top10_weight",
                   "top10_return_share"]].to_string())
    print("\nstress tests:")
    print(stress.to_string(index=False))
    print("\ninteresting periods:")
    print(periods.to_string(index=False))


def _write_report(conn, out, summary, stress, periods, breadth, cpi, cpi_shares, cpi_notes,
                  reference) -> None:
    now = datetime.now(timezone.utc)
    md = [
        "# GE500 Index Lab report",
        f"\nGenerated {now:%Y-%m-%d %H:%M}Z by `python -m ge500 index compare`. "
        "All numbers computed from `daily_price_stats` in the local database; "
        "nothing in this file is hand-entered.",
        "\n## Data coverage & provenance\n", "```", _coverage_note(conn), "```",
        "\n**Caveats:** `source_historical` rows come from the wiki `/timeseries` "
        "endpoint, which only serves items present in TODAY'S mapping — pre-collector "
        "history is survivorship-biased and is treated as a backcast approximation of "
        "the tradeable universe. With ~1 year of usable history, 6-month seasoning "
        "rules and multi-year regime behavior cannot be backtested yet.",
        "\n## Candidate summary\n",
        summary.to_markdown(),
        "\n## Stress tests\n",
        "`index_impact` is the index return attributable to the shock on the shock "
        "date (a +500% single-item spike, or an 80% crash of the largest constituent). "
        "`removal` rows re-run the simulation with the 10 highest-volume items deleted.\n",
        stress.to_markdown(index=False),
        "\n## Interesting periods (dates only — causes deliberately not asserted)\n",
        periods.to_markdown(index=False),
        "\n## Breadth (latest 14 days)\n",
        breadth.tail(14).round(3).to_markdown(),
        "\n## CPI basket experiments\n",
        "Latest basket index levels (base 100 at series start):\n",
        cpi.tail(1).round(2).to_markdown(),
        "\nLargest single-item shares per basket:\n",
        cpi_shares.sort_values("share_of_basket", ascending=False)
        .groupby("basket").head(3).to_markdown(index=False),
    ]
    if cpi_notes:
        md += ["\nUnresolvable basket items:\n"] + [f"- {n}" for n in cpi_notes]
    (out / "index_lab_report.md").write_text("\n".join(md), encoding="utf-8")
