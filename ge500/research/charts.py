"""Chart rendering for research packets.

Charts are research/production assets, not the website's SVGs. Each returns a
(filename, caption, what_to_notice, provenance, caveat) record so the brief can
describe every image without a human re-deriving what it shows.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ge500.research import metrics as M  # noqa: E402
from ge500.research.data import EQUIPMENT_SECTORS, SUPPLY_SECTORS, ResearchData  # noqa: E402

BG = "#0e1216"
FG = "#e8eef5"
DIM = "#93a1b1"
GRID = "#1c242e"
UP = "#37d67a"
DOWN = "#ff5f56"
ACCENT = "#f0b429"
BLUE = "#4aa3df"


@dataclass
class ChartRecord:
    filename: str
    title: str
    shows: str
    notice: str
    supports: str
    provenance: str
    caveat: str = ""


def _style(ax, title: str, ylabel: str = ""):
    ax.set_facecolor(BG)
    ax.figure.set_facecolor(BG)
    ax.set_title(title, color=FG, fontsize=13, loc="left", pad=12)
    ax.tick_params(colors=DIM, labelsize=9)
    for spine in ax.spines.values():
        spine.set_color(GRID)
    ax.grid(color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    if ylabel:
        ax.set_ylabel(ylabel, color=DIM, fontsize=10)


def _save(fig, out_dir: Path, name: str) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_dir / name, dpi=130, facecolor=BG)
    plt.close(fig)
    return name


def supplies_vs_equipment(d: ResearchData, out: Path) -> ChartRecord:
    eq = M.basket_index(d.values, EQUIPMENT_SECTORS) * 100
    sup = M.basket_index(d.values, SUPPLY_SECTORS) * 100
    fig, ax = plt.subplots(figsize=(11, 5.5))
    sup.plot(ax=ax, color=UP, lw=1.8, label="Supplies (mean of 5 sector indices)")
    eq.plot(ax=ax, color=DOWN, lw=1.8, label="Equipment (mean of 4 sector indices)")
    ax.axhline(100, color=DIM, lw=0.8, ls="--")
    _style(ax, "OSRS supplies vs equipment, both rebased to 100", "index (start = 100)")
    ax.legend(facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=9)
    name = _save(fig, out, "headline_chart.png")
    return ChartRecord(
        name, "Supplies vs equipment",
        "Two unweighted averages of sector indices, each rebased to 100 at the start.",
        f"Supplies end at {sup.iloc[-1]:.0f}, equipment at {eq.iloc[-1]:.0f}.",
        "That supply prices and equipment prices moved in opposite directions."
        if (sup.iloc[-1] - 100) * (eq.iloc[-1] - 100) < 0 else
        "That supply prices and equipment prices moved by different amounts.",
        "RECONSTRUCTED until Sep 2026, OBSERVED after",
        "Averages of sector indices, not traded-value-weighted aggregates.")


def sector_longrun(d: ResearchData, out: Path) -> ChartRecord:
    fig, ax = plt.subplots(figsize=(11, 6))
    order = []
    for name in d.sector_names():
        s = d.series(name)
        if len(s) < 400:
            continue
        norm = s / s.iloc[0] * 100
        order.append((norm.iloc[-1], name, norm))
    order.sort(reverse=True)
    cmap = plt.get_cmap("turbo")
    for i, (_last, name, norm) in enumerate(order):
        norm.plot(ax=ax, lw=1.4, label=name, color=cmap(i / max(1, len(order) - 1)))
    ax.axhline(100, color=DIM, lw=0.8, ls="--")
    _style(ax, "Every GE500 sector index since inception (rebased to 100)", "index")
    ax.legend(facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=7.5, ncol=2)
    name = _save(fig, out, "longrun_chart.png")
    return ChartRecord(
        name, "All sector indices",
        "All 13 published sector indices rebased to a common 100 start.",
        "Supply sectors occupy the top of the chart; equipment sectors the bottom.",
        "That the split is systematic rather than one sector's story.",
        "RECONSTRUCTED / OBSERVED",
        "Each sector index uses the tightest cap feasible for its own universe size.")


def ge500_vs_equal_weight(d: ResearchData, out: Path) -> ChartRecord:
    ge, ew = d.series("GE500"), d.series("GE500 Equal Weight")
    common = ge.index.intersection(ew.index)
    fig, ax = plt.subplots(figsize=(11, 5.5))
    (ge.loc[common] / ge.loc[common].iloc[0] * 100).plot(ax=ax, color=BLUE, lw=1.8,
                                                         label="GE500 (traded-value weighted)")
    (ew.loc[common] / ew.loc[common].iloc[0] * 100).plot(ax=ax, color=ACCENT, lw=1.8,
                                                         label="GE500 Equal Weight")
    ax.axhline(100, color=DIM, lw=0.8, ls="--")
    _style(ax, "The headline index vs the typical constituent", "index (start = 100)")
    ax.legend(facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=9)
    name = _save(fig, out, "sector_comparison.png")
    return ChartRecord(
        name, "GE500 vs equal weight",
        "The same 500 constituents weighted two different ways.",
        "The lines cross early and diverge; the weighting choice flips the sign.",
        "That the headline index is dominated by a minority of heavyweight items.",
        "RECONSTRUCTED / OBSERVED",
        "Both indices share constituents; only the weights differ.")


def drawdown(d: ResearchData, out: Path) -> ChartRecord:
    ge = d.series("GE500")
    dd = (ge / ge.cummax() - 1) * 100
    fig, ax = plt.subplots(figsize=(11, 4.2))
    ax.fill_between(dd.index, dd.values, 0, color=DOWN, alpha=0.35)
    dd.plot(ax=ax, color=DOWN, lw=1.2)
    ax.axhline(-20, color=ACCENT, lw=1, ls="--", label="-20% (bear-phase rule)")
    _style(ax, "GE500 drawdown from record high", "% below record")
    ax.legend(facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=9)
    name = _save(fig, out, "drawdown_chart.png")
    return ChartRecord(
        name, "GE500 drawdown",
        "How far GE500 sits below its own running record high.",
        "How long the index has spent more than 20% below its record.",
        "The duration and depth of the decline.",
        "RECONSTRUCTED / OBSERVED",
        "Drawdown is measured against the published index, not against real purchasing power.")


def real_vs_nominal(d: ResearchData, out: Path) -> ChartRecord | None:
    if d.bond.empty:
        return None
    bond = d.bond[d.bond.index >= d.start]
    ge = d.series("GE500")
    real = M.deflate(ge, bond)
    if real.empty:
        return None
    fig, ax = plt.subplots(figsize=(11, 5.5))
    (ge / ge.iloc[0] * 100).plot(ax=ax, color=BLUE, lw=1.8, label="GE500 (nominal gp)")
    (real * 100).plot(ax=ax, color=DOWN, lw=1.8, label="GE500 deflated by Bond price")
    (bond / bond.iloc[0] * 100).plot(ax=ax, color=ACCENT, lw=1.4, ls="--",
                                     label="Old School Bond (gp)")
    ax.axhline(100, color=DIM, lw=0.8, ls="--")
    _style(ax, "Nominal vs Bond-deflated GE500", "index (start = 100)")
    ax.legend(facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=9)
    name = _save(fig, out, "relevant_events.png")
    return ChartRecord(
        name, "Real vs nominal",
        "GE500 in gp, GE500 divided by the Bond price, and the Bond price itself.",
        "The gap between the blue and red lines is the gp's loss of value against the Bond.",
        "That nominal gp prices understate how much cheaper goods became in Bond terms.",
        "RECONSTRUCTED",
        "The Bond's real-currency price is set by Jagex, not a market. This is a "
        "gp-denominated benchmark, not an exchange rate.")


def constituent_contributions(d: ResearchData, out: Path) -> ChartRecord | None:
    changes = M.item_price_change(d.wg, d.start, d.end)
    if changes.empty:
        return None
    tracked = d.items[["item_id", "median_tv_90d", "in_ge500"]]
    merged = changes.merge(tracked, on="item_id", how="left")
    liquid = merged[(merged["in_ge500"] == True)].nlargest(30, "median_tv_90d")  # noqa: E712
    liquid = liquid.sort_values("change")
    fig, ax = plt.subplots(figsize=(11, 8))
    colours = [UP if c > 0 else DOWN for c in liquid["change"]]
    ax.barh(liquid["name"], liquid["change"] * 100, color=colours)
    ax.axvline(0, color=DIM, lw=1)
    _style(ax, "Price change of the 30 most-traded GE500 constituents", "% change")
    ax.tick_params(axis="y", labelsize=8)
    name = _save(fig, out, "constituent_contributions.png")
    return ChartRecord(
        name, "Constituent price changes",
        "Percentage price change of the 30 largest constituents over the full window.",
        "Enormous dispersion: some flagship items more than doubled, others lost most of their value.",
        "That sector averages conceal very large item-level moves.",
        "RECONSTRUCTED",
        "Only items priced on both endpoints appear, so items released mid-window are absent.")


def breadth_vs_index(d: ResearchData, out: Path) -> ChartRecord | None:
    if d.breadth.empty:
        return None
    ge = d.series("GE500")
    b = d.breadth.reindex(ge.index).dropna(subset=["pct_up"])
    if b.empty:
        return None
    fig, axes = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True)
    ge.loc[b.index].plot(ax=axes[0], color=BLUE, lw=1.5)
    _style(axes[0], "GE500", "level")
    (b["pct_up"] * 100).rolling(7).mean().plot(ax=axes[1], color=ACCENT, lw=1.4,
                                               label="% of items advancing (7d avg)")
    axes[1].axhline(50, color=DIM, lw=0.8, ls="--")
    _style(axes[1], "Market breadth", "%")
    axes[1].legend(facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=9)
    name = _save(fig, out, "breadth_chart.png")
    return ChartRecord(
        name, "Index vs breadth",
        "The index level against the share of constituents advancing.",
        "Days where the index rises while most items fall.",
        "That headline direction and typical-item direction can disagree.",
        "OBSERVED",
        "Breadth is only measurable where a full cross-section exists.")
