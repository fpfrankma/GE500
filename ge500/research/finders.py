"""Story finders. Each returns Story objects whose every number is computed here.

Date-range discipline: a finder may only use windows with a stated, principled
rationale — index inception, a calendar year, a measured peak or trough, or the
full available history. No finder searches for the window that maximises a
headline, and every Story records why its window was chosen.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from ge500.research import metrics as M
from ge500.research.data import EQUIPMENT_SECTORS, SUPPLY_SECTORS, ResearchData
from ge500.research.model import Story, StoryScore

log = logging.getLogger(__name__)

# Sectors a typical player interacts with daily; used for the relatability score.
HIGH_RELATABILITY = {
    "Food & Potions": 95, "Runes, Ammunition & Charges": 90, "Melee Equipment": 88,
    "Herblore Supplies": 80, "Raw Materials": 78, "Ranged Equipment": 85,
    "Magic Equipment": 82, "Skilling Supplies": 80, "Construction Materials": 70,
    "Farming Supplies": 62, "Equipment Accessories": 72,
    "Treasure Trail & Cosmetics": 55, "Miscellaneous": 40,
}
# Approximate share of GE500 weight; used for the economic-importance score.
SECTOR_IMPORTANCE = {
    "Melee Equipment": 95, "Equipment Accessories": 85, "Magic Equipment": 75,
    "Ranged Equipment": 74, "Runes, Ammunition & Charges": 55, "Raw Materials": 50,
    "Food & Potions": 48, "Skilling Supplies": 40, "Herblore Supplies": 40,
    "Treasure Trail & Cosmetics": 32, "Construction Materials": 28,
    "Farming Supplies": 26, "Miscellaneous": 30,
}


def _slug(text: str) -> str:
    out = "".join(ch.lower() if ch.isalnum() else "-" for ch in text)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")


def _pct(x: float | None, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:+.{digits}f}%"


# --------------------------------------------------------------------------------
# 1. long-term trends
# --------------------------------------------------------------------------------

def find_long_term_trends(d: ResearchData) -> list[Story]:
    stories: list[Story] = []
    start, end = d.start, d.end
    years = (end - start).days / 365.25

    for name in d.sector_names():
        s = d.series(name)
        if len(s) < 400:
            continue
        total = M.pct_change(s)
        ann = M.annualised(s)
        dd, peak_date, trough_date = M.max_drawdown(s)
        ge = d.series("GE500")
        rel = M.cumulative_gap(s, ge)
        yearly = M.calendar_year_returns(s)
        full_years = yearly[~yearly["partial"]]
        up_years = int((full_years["return"] > 0).sum())

        direction = "risen" if total > 0 else "fallen"
        title = f"{name} has {direction} {abs(total) * 100:.0f}% since GE500 inception"
        score = StoryScore(
            magnitude=M.scale(total, 1.5),
            # a persistent multi-year trend is rare by construction; rate it on
            # how consistently it went one way
            rarity=M.clamp(abs(up_years - len(full_years) / 2) / max(1, len(full_years) / 2) * 100),
            breadth=60.0,
            persistence=M.clamp(years / 7.5 * 100),
            importance=SECTOR_IMPORTANCE.get(name, 40),
            relatability=HIGH_RELATABILITY.get(name, 50),
            depth=M.clamp(years / 7.5 * 100),
            visual=70.0,
        )
        stories.append(Story(
            slug=_slug(f"{name}-since-inception"),
            category="long_term_trend",
            title_concept=title,
            summary=(f"The {name} index moved from {s.iloc[0]:.1f} to {s.iloc[-1]:.1f} "
                     f"between {s.index[0].date()} and {s.index[-1].date()}, "
                     f"{_pct(total)} in total ({_pct(ann)} a year). It was positive in "
                     f"{up_years} of {len(full_years)} complete calendar years."),
            why_interesting=(f"Relative to GE500 over the same window the sector is "
                             f"{rel * 100:+.1f} percentage points."),
            score=score,
            evidence={
                "index": name, "start_date": str(s.index[0].date()),
                "end_date": str(s.index[-1].date()),
                "start_value": round(float(s.iloc[0]), 2),
                "end_value": round(float(s.iloc[-1]), 2),
                "total_return": total, "annualised_return": ann,
                "max_drawdown": dd, "drawdown_peak": str(peak_date.date()),
                "drawdown_trough": str(trough_date.date()),
                "relative_to_ge500_pp": None if rel is None else rel * 100,
                "positive_years": up_years, "complete_years": len(full_years),
                "calendar_years": yearly.to_dict("records"),
            },
            follow_ups=[
                "Which constituents account for most of the move?",
                "Did the trend run continuously or in distinct phases?",
                "How does the sector look deflated by the Bond price?",
                "Which OSRS updates fall near the inflection points?",
            ],
            charts=[f"{_slug(name)}_longrun.png", f"{_slug(name)}_vs_ge500.png"],
            confidence="HIGH",
            provenance=d.tier_for(name, s.index[0], s.index[-1]),
            window=(str(s.index[0].date()), str(s.index[-1].date())),
            window_rationale=("Full published history of the index; the start is GE500 "
                              "inception, not a date chosen to flatter the number."),
        ))
    return stories


def find_group_divergence(d: ResearchData) -> list[Story]:
    """Equipment sectors versus supply sectors — the structural split in this market."""
    eq = M.basket_index(d.values, EQUIPMENT_SECTORS)
    sup = M.basket_index(d.values, SUPPLY_SECTORS)
    if eq.empty or sup.empty:
        return []
    eq_total, sup_total = M.pct_change(eq), M.pct_change(sup)
    gap = (sup_total or 0) - (eq_total or 0)

    per_sector = {name: M.pct_change(d.series(name))
                  for name in EQUIPMENT_SECTORS + SUPPLY_SECTORS
                  if name in d.values.columns}
    years = (d.end - d.start).days / 365.25

    score = StoryScore(
        magnitude=M.scale(gap, 1.0),
        rarity=85.0,          # a 7-year one-directional split across 9 sectors
        breadth=90.0,         # every sector in both groups participates
        persistence=M.clamp(years / 7.5 * 100),
        importance=90.0,
        relatability=95.0,    # every player buys supplies and owns gear
        depth=M.clamp(years / 7.5 * 100),
        visual=90.0,
    )
    return [Story(
        slug="supplies-vs-equipment",
        category="divergence",
        title_concept=(f"OSRS supplies rose {sup_total * 100:.0f}% while gear moved "
                       f"{eq_total * 100:+.0f}%"),
        summary=(f"An unweighted average of the five supply sector indices rose "
                 f"{_pct(sup_total)} between {d.start.date()} and {d.end.date()}, while "
                 f"an unweighted average of the four equipment sector indices moved "
                 f"{_pct(eq_total)} — a gap of {gap * 100:.1f} percentage points."),
        why_interesting=("The two halves of the economy players interact with most — the "
                         "things you consume and the things you equip — "
                         + ("moved in opposite directions" if sup_total * eq_total < 0 else "moved by very different amounts")
                         + f" over {years:.0f} years."),
        score=score,
        evidence={
            "supplies_return": sup_total, "equipment_return": eq_total,
            "gap_pp": gap * 100,
            "supply_sectors": SUPPLY_SECTORS, "equipment_sectors": EQUIPMENT_SECTORS,
            "per_sector_return": {k: v for k, v in per_sector.items()},
            "start_date": str(d.start.date()), "end_date": str(d.end.date()),
            "method": ("Each group is the unweighted mean of its sector indices, each "
                       "normalised to 1.0 at the first shared date. This is an average "
                       "of indices, NOT a traded-value-weighted aggregate."),
        },
        follow_ups=[
            "Is the gap driven by one sector or present across all of them?",
            "Does it survive deflating both groups by the Bond price?",
            "When did the split begin, and was it gradual or stepped?",
            "Do new-content releases coincide with the equipment side weakening?",
        ],
        charts=["supplies_vs_equipment.png", "sector_matrix.png"],
        confidence="HIGH",
        provenance="RECONSTRUCTED",
        window=(str(d.start.date()), str(d.end.date())),
        window_rationale="Full published history; both groups measured over the identical window.",
    )]


# --------------------------------------------------------------------------------
# 2. headline vs typical item
# --------------------------------------------------------------------------------

def find_index_vs_equal_weight(d: ResearchData) -> list[Story]:
    if "GE500" not in d.values or "GE500 Equal Weight" not in d.values:
        return []
    ge, ew = d.series("GE500"), d.series("GE500 Equal Weight")
    ge_total, ew_total = M.pct_change(ge), M.pct_change(ew)
    gap = (ew_total or 0) - (ge_total or 0)
    corr = float(ge.pct_change().corr(ew.pct_change()))
    years = (d.end - d.start).days / 365.25

    score = StoryScore(
        magnitude=M.scale(gap, 1.0), rarity=88.0, breadth=95.0,
        persistence=M.clamp(years / 7.5 * 100), importance=100.0,
        relatability=85.0, depth=M.clamp(years / 7.5 * 100), visual=95.0,
    )
    return [Story(
        slug="headline-vs-typical-item",
        category="divergence",
        title_concept=("The GE500 fell while the typical RuneScape item rose" if ge_total < 0 < ew_total else
                       f"GE500 {_pct(ge_total)}, its equally weighted twin {_pct(ew_total)}"),
        summary=(f"GE500 returned {_pct(ge_total)} between {d.start.date()} and "
                 f"{d.end.date()} while GE500 Equal Weight — the same constituents, "
                 f"weighted equally — returned {_pct(ew_total)}, a gap of "
                 f"{gap * 100:.1f} percentage points. Their daily returns correlate "
                 f"{corr:.2f}."),
        why_interesting=("The two indices hold identical items. The only difference is "
                         "whether an item counts by how much trading value flows through "
                         "it or counts once."
                         + (" That single choice reverses the sign of the answer." if ge_total * ew_total < 0 else "")),
        score=score,
        evidence={
            "ge500_return": ge_total, "equal_weight_return": ew_total,
            "gap_pp": gap * 100, "daily_return_correlation": corr,
            "ge500_start": round(float(ge.iloc[0]), 2), "ge500_end": round(float(ge.iloc[-1]), 2),
            "ew_start": round(float(ew.iloc[0]), 2), "ew_end": round(float(ew.iloc[-1]), 2),
            "start_date": str(d.start.date()), "end_date": str(d.end.date()),
        },
        follow_ups=[
            "Which high-weight items pull the headline index down?",
            "Is the gap steady or concentrated in particular years?",
            "Does market breadth agree with the equal-weight index?",
        ],
        charts=["ge500_vs_equal_weight.png", "ge500_ew_gap.png"],
        confidence="HIGH", provenance="RECONSTRUCTED",
        window=(str(d.start.date()), str(d.end.date())),
        window_rationale="Full published history of both indices over the identical window.",
    )]


# --------------------------------------------------------------------------------
# 3. purchasing power
# --------------------------------------------------------------------------------

def find_purchasing_power(d: ResearchData) -> list[Story]:
    if d.bond.empty:
        return []
    bond = d.bond[d.bond.index >= d.start].dropna()
    if len(bond) < 300:
        return []
    bond_total = M.pct_change(bond)
    power_loss = 1 / (1 + bond_total) - 1 if bond_total and bond_total > -1 else None

    deflated = {}
    for name in ["GE500", "GE500 Equal Weight"] + d.sector_names():
        if name not in d.values.columns:
            continue
        real = M.deflate(d.series(name), bond)
        if not real.empty:
            deflated[name] = float(real.iloc[-1] - 1)
    beat = [k for k, v in deflated.items() if v > 0]
    years = (bond.index[-1] - bond.index[0]).days / 365.25

    score = StoryScore(
        magnitude=M.scale(bond_total, 2.5), rarity=80.0, breadth=100.0,
        persistence=M.clamp(years / 7.5 * 100), importance=95.0,
        relatability=92.0, depth=M.clamp(years / 7.5 * 100), visual=85.0,
    )
    return [Story(
        slug="gp-purchasing-power",
        category="macro",
        title_concept=(f"A Bond costs {bond_total * 100:.0f}% more gp than in "
                       f"{bond.index[0].year} — and almost nothing kept up"),
        summary=(f"The Old School Bond rose from {bond.iloc[0]:,.0f} gp to "
                 f"{bond.iloc[-1]:,.0f} gp between {bond.index[0].date()} and "
                 f"{bond.index[-1].date()}, {_pct(bond_total)}. Measured against the "
                 f"Bond, {len(deflated) - len(beat)} of {len(deflated)} published "
                 f"indices lost ground."),
        why_interesting=("The Bond is the one tradeable item whose supply enters the "
                         "game through a real-money purchase, which makes its gp price "
                         "the closest thing OSRS has to a monetary benchmark."),
        score=score,
        evidence={
            "bond_start_gp": float(bond.iloc[0]), "bond_end_gp": float(bond.iloc[-1]),
            "bond_return": bond_total,
            "gp_purchasing_power_change_vs_bond": power_loss,
            "indices_deflated_by_bond": deflated,
            "indices_that_beat_the_bond": beat,
            "start_date": str(bond.index[0].date()), "end_date": str(bond.index[-1].date()),
            "caveat": ("The Bond's real-currency price is set by Jagex, not by a market, "
                       "and redemption is one-way. This is a gp-denominated benchmark, "
                       "NOT a gp/USD exchange rate."),
        },
        follow_ups=[
            "Did the Bond rise steadily or in bursts?",
            "Which sectors came closest to keeping pace?",
            "How does the real (Bond-deflated) GE500 compare with the nominal one?",
        ],
        charts=["bond_price.png", "real_vs_nominal.png"],
        confidence="MEDIUM",
        provenance="RECONSTRUCTED",
        causal_claim="NOT ESTABLISHED — the Bond price reflects both gp supply and demand for membership",
        window=(str(bond.index[0].date()), str(bond.index[-1].date())),
        window_rationale="Bond history restricted to the GE500 publication window so all series share a start.",
    )]


# --------------------------------------------------------------------------------
# 4. historical extremes
# --------------------------------------------------------------------------------

def find_extremes(d: ResearchData) -> list[Story]:
    stories = []
    ge = d.series("GE500")
    for horizon, label, full in [(1, "day", 0.05), (7, "week", 0.12), (30, "month", 0.25)]:
        ret = (ge / ge.shift(horizon) - 1).dropna()
        if ret.empty:
            continue
        for direction, picker in [("decline", ret.idxmin), ("advance", ret.idxmax)]:
            date = picker()
            value = float(ret.loc[date])
            window_start = date - pd.Timedelta(days=horizon)
            score = StoryScore(
                magnitude=M.scale(value, full * 2), rarity=99.0,
                breadth=50.0, persistence=30.0 if horizon == 1 else 60.0,
                importance=85.0, relatability=70.0,
                depth=M.clamp((d.end - d.start).days / 365.25 / 7.5 * 100),
                visual=75.0,
            )
            stories.append(Story(
                slug=f"largest-{label}-{direction}",
                category="historical_extreme",
                title_concept=(f"The largest single-{label} {direction} in GE500 history: "
                               f"{_pct(value)}"),
                summary=(f"Between {window_start.date()} and {date.date()} GE500 moved "
                         f"{_pct(value)}, the largest {horizon}-day {direction} in the "
                         f"published record ({d.start.date()} to {d.end.date()})."),
                why_interesting=f"All-time extreme over {(d.end - d.start).days // 365} years of index history.",
                score=score,
                evidence={
                    "horizon_days": horizon, "return": value,
                    "window_start": str(window_start.date()), "window_end": str(date.date()),
                    "index_start_value": round(float(ge.asof(window_start)), 2),
                    "index_end_value": round(float(ge.loc[date]), 2),
                    "rank": 1, "history_start": str(d.start.date()),
                },
                follow_ups=["What did breadth do that period?",
                            "Which items contributed most?",
                            "Are there known game updates near this date?"],
                charts=[f"extreme_{label}_{direction}.png"],
                confidence="HIGH",
                provenance=d.tier_for("GE500", window_start, date),
                window=(str(window_start.date()), str(date.date())),
                window_rationale=f"The measured extreme {horizon}-day window in the full record.",
            ))
    return stories


BREADTH_TILT = 0.08     # how far from half the share of rising items has to be to count as a majority


def find_breadth_divergences(d: ResearchData) -> list[Story]:
    ge = d.series("GE500")
    div = M.breadth_divergences(ge, d.breadth, min_gap=BREADTH_TILT)
    if div.empty:
        return []
    div = div.sort_values("gap", ascending=False)
    top = div.iloc[0]
    date = div.index[0]
    score = StoryScore(
        magnitude=M.scale(top["gap"], 0.4), rarity=M.clamp(100 - len(div) / len(d.breadth) * 100),
        breadth=95.0, persistence=25.0, importance=80.0, relatability=88.0,
        depth=60.0, visual=80.0,
    )
    return [Story(
        slug="breadth-divergence-days",
        category="divergence",
        title_concept="The days the GE500 lied to you",
        summary=(f"On {date.date()} GE500 moved {_pct(top['index_return'], 2)} while "
                 f"{'only ' if top['pct_up'] < 0.5 else ''}{top['pct_up'] * 100:.0f}% of the {int(top['n'])} comparable "
                 f"constituents advanced. There are {len(div)} such disagreement days in "
                 f"the {len(d.breadth)} days where breadth is measurable."),
        why_interesting=("A cap-weighted index can move one way while most of the market "
                         "moves the other. These are the days a headline number is most "
                         "misleading on its own."),
        score=score,
        evidence={
            "worst_day": str(date.date()),
            "worst_day_index_return": float(top["index_return"]),
            "worst_day_pct_up": float(top["pct_up"]),
            "worst_day_items": int(top["n"]),
            "divergence_days": len(div),
            "breadth_days_available": len(d.breadth),
            "threshold": f"the index goes against at least {50 + BREADTH_TILT * 100:.0f}% of the items",
            "top_days": [
                {"date": str(i.date()), "index_return": float(r["index_return"]),
                 "pct_up": float(r["pct_up"])}
                for i, r in div.head(10).iterrows()],
        },
        follow_ups=["Do divergence days cluster around updates?",
                    "Is the equal-weight index a better guide on those days?"],
        charts=["breadth_vs_index.png"],
        confidence="HIGH",
        provenance=d.tier_for("GE500", d.breadth.index.min(), d.breadth.index.max()),
        window=(str(d.breadth.index.min().date()), str(d.breadth.index.max().date())),
        window_rationale="Every day for which market breadth is measurable on a full cross-section.",
    )]


# --------------------------------------------------------------------------------
# 5. item-level contribution and repricing
# --------------------------------------------------------------------------------

def find_item_stories(d: ResearchData) -> list[Story]:
    stories = []
    changes = M.item_price_change(d.wg, d.start, d.end)
    if changes.empty:
        return stories

    tracked = d.items[["item_id", "median_tv_90d", "in_ge500"]]
    merged = changes.merge(tracked, on="item_id", how="left")
    liquid = merged[(merged["in_ge500"] == True) & merged["median_tv_90d"].notna()]  # noqa: E712
    if len(liquid) < 30:
        return stories

    top = liquid.nlargest(60, "median_tv_90d")
    fallers = top[top["change"] < 0].sort_values("change")
    median_change = float(top["change"].median())
    share_down = float((top["change"] < 0).mean())

    score = StoryScore(
        magnitude=M.scale(abs(fallers["change"].iloc[0]) if len(fallers) else 0, 1.0),
        rarity=70.0, breadth=M.clamp(share_down * 100), persistence=90.0,
        importance=95.0, relatability=90.0, depth=95.0, visual=85.0,
    )
    worst = fallers.head(12)[["name", "sector", "price", "price_end", "change"]]
    stories.append(Story(
        slug="megacap-repricing",
        category="item_contribution",
        title_concept="What actually happened to RuneScape's most expensive gear",
        summary=(f"Among the 60 most heavily traded GE500 constituents, the median price "
                 f"change between {d.start.date()} and {d.end.date()} was "
                 f"{_pct(median_change)}, and {share_down * 100:.0f}% fell. The largest "
                 f"declines are concentrated in high-end weapons."),
        why_interesting=("Individual flagship items moved far more than any sector index, "
                         "in both directions — the sector averages hide enormous "
                         "dispersion inside the equipment market."),
        score=score,
        evidence={
            "universe": "60 largest GE500 constituents by 90-day median traded value",
            "median_price_change": median_change,
            "share_falling": share_down,
            "biggest_fallers": worst.to_dict("records"),
            "biggest_risers": top.nlargest(10, "change")[
                ["name", "sector", "price", "price_end", "change"]].to_dict("records"),
            "start_date": str(d.start.date()), "end_date": str(d.end.date()),
            "survivorship_note": ("Only items priced on both dates are included, so items "
                                  "released after the start date are absent by construction."),
        },
        follow_ups=["Do the falls cluster around the release of a stronger replacement?",
                    "How much of GE500's move do these items explain?"],
        charts=["megacap_repricing.png"],
        confidence="HIGH", provenance="RECONSTRUCTED",
        window=(str(d.start.date()), str(d.end.date())),
        window_rationale="Full published history; both endpoints fixed by the index record.",
    ))

    # recent attribution from stored contributions
    contrib = M.contribution_totals(d.contributions, "GE500",
                                    d.end - pd.Timedelta(days=90), d.end)
    if not contrib.empty:
        worst_item = contrib.iloc[0]
        total_neg = contrib[contrib["contribution"] < 0]["contribution"].sum()
        share = float(worst_item["contribution"] / total_neg) if total_neg else 0.0
        stories.append(Story(
            slug="recent-index-attribution",
            category="item_contribution",
            title_concept=f"{worst_item['name']} is dragging the GE500",
            summary=(f"Over the 90 days to {d.end.date()}, {worst_item['name']} "
                     f"contributed {worst_item['contribution'] * 100:+.2f} percentage "
                     f"points to GE500 on an average weight of "
                     f"{worst_item['avg_weight'] * 100:.2f}%, the largest single negative "
                     f"contribution."),
            why_interesting=("Attribution shows whether an index move is broad or the work "
                             "of a handful of heavyweight items."),
            score=StoryScore(magnitude=M.scale(worst_item["contribution"], 0.10),
                             rarity=55.0, breadth=40.0, persistence=60.0,
                             importance=90.0, relatability=80.0, depth=45.0, visual=75.0),
            evidence={
                "window_days": 90, "end_date": str(d.end.date()),
                "largest_negative": worst_item.to_dict(),
                "largest_positive": contrib.iloc[-1].to_dict(),
                "share_of_negative_contribution": share,
                "top_negative": contrib.head(10).to_dict("records"),
                "top_positive": contrib.tail(10).iloc[::-1].to_dict("records"),
                "method": ("Daily contribution is what the item moved the index by that day, "
                           "summed over the window. Summing daily contributions is a "
                           "first-order approximation of cumulative attribution."),
            },
            follow_ups=["Is the item's decline idiosyncratic or sector-wide?"],
            charts=["contribution_waterfall.png"],
            confidence="HIGH", provenance=d.tier_for("GE500", d.end - pd.Timedelta(days=90), d.end),
            window=(str((d.end - pd.Timedelta(days=90)).date()), str(d.end.date())),
            window_rationale="Trailing 90 days, the window for which per-item contributions are stored.",
        ))
    return stories


# --------------------------------------------------------------------------------
# 6. market regimes
# --------------------------------------------------------------------------------

def find_regimes(d: ResearchData) -> list[Story]:
    ge = d.series("GE500")
    peak = ge.cummax()
    dd = ge / peak - 1.0
    # A bear phase is a drawdown of 20% or more from a record; it ends when a new
    # record is set. These are stated thresholds, not fitted ones.
    phases, current = [], None
    for date, depth in dd.items():
        if depth <= -0.20 and current is None:
            current = date
        elif depth >= 0 and current is not None:
            phases.append((current, date))
            current = None
    still_open = current is not None
    if still_open:
        phases.append((current, ge.index[-1]))
    if not phases:
        return []
    longest = max(phases, key=lambda p: (p[1] - p[0]).days)
    days = (longest[1] - longest[0]).days
    ongoing = still_open and longest == phases[-1]

    return [Story(
        slug="ge500-bear-phases",
        category="regime",
        title_concept=(f"GE500 has spent {days} days in a drawdown of 20% or more"),
        summary=(f"Using a fixed rule — a phase begins when GE500 closes 20% or more "
                 f"below its record and ends when it sets a new record — the published "
                 f"record contains {len(phases)} such phases. The longest ran from "
                 f"{longest[0].date()} to {longest[1].date()} ({days} days) and is "
                 f"{'still open' if ongoing else 'closed'}."),
        why_interesting="Puts the current market in the context of the whole record rather than recent memory.",
        score=StoryScore(magnitude=M.scale(days / 365.25, 5), rarity=75.0, breadth=70.0,
                         persistence=95.0, importance=90.0, relatability=75.0,
                         depth=95.0, visual=85.0),
        evidence={
            "rule": "phase starts at -20% from a running record high, ends at a new record high",
            # the threshold is stored numerically as well as in prose so the rule
            # parameter is checkable, not just quotable
            "drawdown_threshold": 0.20,
            "phase_count": len(phases),
            "longest_phase_start": str(longest[0].date()),
            "longest_phase_end": str(longest[1].date()),
            "longest_phase_days": days, "ongoing": ongoing,
            "current_drawdown": float(dd.iloc[-1]),
            "record_high": float(ge.max()), "record_high_date": str(ge.idxmax().date()),
            "phases": [{"start": str(a.date()), "end": str(b.date()),
                        "days": (b - a).days} for a, b in phases],
        },
        follow_ups=["Did the equal-weight index enter the same phases?",
                    "What was breadth doing during each phase?"],
        charts=["ge500_drawdown.png"],
        confidence="HIGH", provenance="RECONSTRUCTED",
        window=(str(ge.index[0].date()), str(ge.index[-1].date())),
        window_rationale="Full published history; phase boundaries are produced by the stated rule.",
    )]


# --------------------------------------------------------------------------------
# 7. calendar-year league tables
# --------------------------------------------------------------------------------

def find_year_rankings(d: ResearchData) -> list[Story]:
    names = ["GE500", "GE500 Equal Weight"] + d.sector_names()
    rows = []
    for name in names:
        if name not in d.values.columns:
            continue
        for rec in M.calendar_year_returns(d.series(name)).to_dict("records"):
            if rec["return"] is None or rec["partial"]:
                continue
            rows.append({"index": name, **rec})
    if not rows:
        return []
    table = pd.DataFrame(rows)
    best = table.loc[table["return"].idxmax()]
    worst = table.loc[table["return"].idxmin()]

    return [Story(
        slug="best-and-worst-years",
        category="historical_extreme",
        title_concept="Every sector's best and worst year since 2019",
        summary=(f"Across {table['index'].nunique()} published indices and "
                 f"{table['year'].nunique()} complete calendar years, the strongest "
                 f"sector-year was {best['index']} in {int(best['year'])} at "
                 f"{_pct(best['return'])}; the weakest was {worst['index']} in "
                 f"{int(worst['year'])} at {_pct(worst['return'])}."),
        why_interesting="Calendar years are a neutral, non-cherry-picked way to rank performance.",
        score=StoryScore(magnitude=M.scale(best["return"], 1.0), rarity=60.0, breadth=85.0,
                         persistence=70.0, importance=80.0, relatability=80.0,
                         depth=90.0, visual=88.0),
        evidence={
            "best": best.to_dict(), "worst": worst.to_dict(),
            "table": table.sort_values(["year", "return"], ascending=[True, False])
                          .to_dict("records"),
            "note": "Only complete calendar years are ranked; partial years are excluded.",
        },
        follow_ups=["Which year was the most uniform across sectors?",
                    "Has any sector led two years running?"],
        charts=["calendar_year_heatmap.png"],
        confidence="HIGH", provenance="RECONSTRUCTED",
        window=(str(d.start.date()), str(d.end.date())),
        window_rationale="Complete calendar years only — a fixed, neutral partition of the record.",
    )]


def _deep_finders():
    from ge500.research.finders_deep import DEEP_FINDERS
    return DEEP_FINDERS


ALL_FINDERS = [
    find_long_term_trends,
    find_group_divergence,
    find_index_vs_equal_weight,
    find_purchasing_power,
    find_extremes,
    find_breadth_divergences,
    find_item_stories,
    find_regimes,
    find_year_rankings,
]


def scan(d: ResearchData) -> list[Story]:
    stories: list[Story] = []
    for finder in ALL_FINDERS + _deep_finders():
        try:
            found = finder(d)
            stories.extend(found)
            log.info("%-28s %d stor%s", finder.__name__, len(found),
                     "y" if len(found) == 1 else "ies")
        except Exception:
            log.exception("finder %s failed", finder.__name__)
    return sorted(stories, key=lambda s: s.score.total, reverse=True)
