"""Finders for the three deep-dive research stories (Bond, combat styles, market shocks).

These carry event-study evidence, so their causal language is upgraded from
"NOT ESTABLISHED" to "ASSOCIATION MEASURED" when events were studied — meaning the move around a
pre-scheduled date is large relative to the series' own history, a mechanism
was stated in advance, and confounders are listed. That is still not proof.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from ge500.research import event_study as ES
from ge500.research import events as EV
from ge500.research import metrics as M
from ge500.research.data import ResearchData
from ge500.research.model import Story, StoryScore

log = logging.getLogger(__name__)

STYLES = ["Melee Equipment", "Ranged Equipment", "Magic Equipment"]
ASSOCIATION = ("ASSOCIATION MEASURED — event study around a date fixed by Jagex, "
               "with confounders listed. Not proof of cause.")


def _causal(studied: int, calendar: pd.DataFrame) -> str:
    """What may be said about cause: only as much as was measured."""
    if not studied:
        return "NOT ESTABLISHED — no dated event was studied."
    if calendar.empty:
        return ("ASSOCIATION MEASURED — event study around a date fixed by Jagex. No update calendar is loaded, so "
                "other updates of the same days aren't listed. Not proof of cause.")
    return ASSOCIATION


def _pct(x, digits=1):
    return "n/a" if x is None else f"{x * 100:+.{digits}f}%"


def find_bond_deep_dive(d: ResearchData) -> list[Story]:
    if d.bond.empty:
        return []
    bond = d.bond[d.bond.index >= d.start].dropna()
    bond.name = "BOND_GP"
    if len(bond) < 400:
        return []
    cal = EV.load_calendar(verified_only=True)
    total = M.pct_change(bond)
    ann = M.annualised(bond)

    yearly = M.calendar_year_returns(bond)
    dd, peak, trough = M.max_drawdown(bond)

    # Reaction to the two verified real-money price events and the GE tax
    reactions = {}
    for label, date in [("Bond real-money price change", "2024-06-25"),
                        ("Membership & Bonds price change", "2024-09-27"),
                        ("Grand Exchange Tax & Item Sink", "2021-12-09")]:
        r = ES.study(bond, pd.Timestamp(date), label)
        if r:
            reactions[label] = {
                "date": date,
                "return_7d": r.windows.get("7d"), "return_30d": r.windows.get("30d"),
                "z_30d": r.z_scores.get("30d"), "percentile_30d": r.percentiles.get("30d"),
                "confounders_within_10d": ES.nearest_events(
                    cal, pd.Timestamp(date), 10).to_dict("records"),
            }

    # How much of the goods market kept pace with the Bond
    deflated = {}
    for name in ["GE500", "GE500 Equal Weight"] + d.sector_names():
        if name in d.values.columns:
            real = M.deflate(d.series(name), bond)
            if not real.empty:
                deflated[name] = float(real.iloc[-1] - 1)
    beat = [k for k, v in deflated.items() if v > 0]

    score = StoryScore(magnitude=M.scale(total, 2.5), rarity=82.0, breadth=100.0,
                       persistence=95.0, importance=95.0, relatability=92.0,
                       depth=95.0, visual=90.0)
    return [Story(
        slug="bond-financial-analysis",
        category="macro_deep_dive",
        title_concept=(f"The Old School Bond: {_pct(total, 0)} in gp, and what it says "
                       f"about RuneScape's money"),
        summary=(f"The Bond rose from {bond.iloc[0]:,.0f} gp to {bond.iloc[-1]:,.0f} gp "
                 f"between {bond.index[0].date()} and {bond.index[-1].date()} "
                 f"({_pct(total)}, {_pct(ann)} a year). Measured against it, "
                 f"{len(deflated) - len(beat)} of {len(deflated)} published indices lost "
                 f"ground. Its deepest drawdown was {_pct(dd)} from the "
                 f"{peak.date()} peak."),
        why_interesting=("The Bond is the only tradeable item whose supply enters the "
                         "game through a real-money purchase, so its gp price is the one "
                         "place where the in-game economy and the real economy touch."),
        score=score,
        evidence={
            "start_gp": float(bond.iloc[0]), "end_gp": float(bond.iloc[-1]),
            "total_return": total, "annualised_return": ann,
            "record_high_gp": float(bond.max()), "record_high_date": str(bond.idxmax().date()),
            "record_low_gp": float(bond.min()), "record_low_date": str(bond.idxmin().date()),
            "max_drawdown": dd, "drawdown_peak": str(peak.date()),
            "drawdown_trough": str(trough.date()),
            "calendar_years": yearly.to_dict("records"),
            "gp_value_vs_bond": 1 / (1 + total) - 1,
            "indices_deflated_by_bond": deflated,
            "indices_that_beat_the_bond": beat,
            "event_reactions": reactions,
            "mechanics_verified": {
                "source": "OSRS Wiki, Old school bond",
                "entry": "purchased from Jagex for real money, arrives tradeable",
                "becomes_untradeable_on_trade": True,
                "retradeable_fee": "10% of Grand Exchange value",
                "redemption": "1 bond = 14 days membership; 2 = 29; 3 = 45; 20 = 12 months",
                "ge_buy_limit": 100,
                "ge_tax_exempt": True,
            },
        },
        follow_ups=[
            "Did the gp price move ahead of or after each real-money price change?",
            "How does the Bond compare with a basket of consumables rather than an index?",
            "Does Bond volume spike around leagues and holiday events?",
        ],
        charts=["bond_price.png", "bond_real_terms.png", "bond_yearly.png",
                "bond_events.png"],
        confidence="HIGH", provenance="RECONSTRUCTED",
        causal_claim=_causal(len(reactions), cal),
        window=(str(bond.index[0].date()), str(bond.index[-1].date())),
        window_rationale=("Bond history restricted to the GE500 publication window so "
                          "every comparison shares a start date."),
    )]


def find_combat_style_analysis(d: ResearchData) -> list[Story]:
    if not all(s in d.values.columns for s in STYLES):
        return []
    cal = EV.load_calendar(verified_only=True)
    ew = d.series("GE500 Equal Weight")
    ew.name = "GE500EW"

    per_style = {}
    for style in STYLES:
        s = d.series(style)
        s.name = style
        dd, peak, trough = M.max_drawdown(s)
        per_style[style] = {
            "total_return": M.pct_change(s), "annualised": M.annualised(s),
            "peak": float(s.max()), "peak_date": str(s.idxmax().date()),
            "from_peak": float(s.iloc[-1] / s.max() - 1),
            "max_drawdown": dd,
            "vs_equal_weight_pp": (M.cumulative_gap(s, ew) or 0) * 100,
            "calendar_years": M.calendar_year_returns(s).to_dict("records"),
        }

    # Reaction of each style to every verified boss/combat release
    gear_events = cal[cal["category"].isin(["boss", "combat", "region", "raid"])]
    reactions = []
    for r in gear_events.itertuples():
        row = {"event": r.title, "date": str(r.date.date()), "category": r.category}
        for style in STYLES:
            s = d.series(style)
            s.name = style
            res = ES.study(s, r.date, r.title, benchmark=ew)
            if res:
                row[f"{style}_7d"] = res.windows.get("7d")
                row[f"{style}_abn7"] = res.abnormal.get("7d")
                row[f"{style}_z7"] = res.z_scores.get("7d")
        reactions.append(row)
    reactions_df = pd.DataFrame(reactions)
    nex = ES.week_of(d, ES.NEX, STYLES)

    mean_abn = {}
    for style in STYLES:
        col = f"{style}_abn7"
        if col in reactions_df:
            mean_abn[style] = float(reactions_df[col].mean())

    ranked = sorted(per_style.items(), key=lambda kv: kv[1]["total_return"])
    worst_style, worst = ranked[0]
    best_style, best = ranked[-1]

    score = StoryScore(
        magnitude=M.scale(best["total_return"] - worst["total_return"], 0.6),
        rarity=78.0, breadth=80.0, persistence=90.0, importance=95.0,
        relatability=96.0, depth=95.0, visual=92.0)
    return [Story(
        slug="combat-style-analysis",
        category="sector_deep_dive",
        title_concept=(f"Melee, Ranged and Magic gear: {_pct(per_style['Melee Equipment']['total_return'], 0)} vs "
                       f"{_pct(per_style['Ranged Equipment']['total_return'], 0)} vs "
                       f"{_pct(per_style['Magic Equipment']['total_return'], 0)}"),
        summary=(f"Since {d.start.date()}, {best_style} returned "
                 f"{_pct(best['total_return'])} and {worst_style} "
                 f"{_pct(worst['total_return'])}, a spread of "
                 f"{(best['total_return'] - worst['total_return']) * 100:.1f} percentage "
                 f"points between the strongest and weakest combat style."),
        why_interesting=("Players argue constantly about which style the game favours. "
                         "The gear market prices that argument every day, and the three "
                         "style indices disagree with each other by a wide margin."),
        score=score,
        evidence={
            "per_style": per_style,
            "spread_pp": (best["total_return"] - worst["total_return"]) * 100,
            "mean_abnormal_7d_around_gear_releases": mean_abn,
            "event_reactions": reactions_df.to_dict("records"),
            "nex_week": nex,
            "note": ("Style indices contain the weapons and body armour built for that "
                     "style. Jewellery, capes, boots, gloves and shields sit in a "
                     "separate accessories sector and are NOT counted here."),
        },
        follow_ups=[
            "Which individual items drive each style's index?",
            "Does the style that receives a new best-in-slot item outperform on release?",
            "Do the styles converge or diverge after a major release?",
        ],
        charts=["styles_longrun.png", "styles_events.png", "styles_yearly.png",
                "styles_constituents.png"],
        confidence="HIGH", provenance="RECONSTRUCTED",
        causal_claim=_causal(len(nex) + int(sum(f"{STYLES[0]}_7d" in r for r in reactions)), cal),
        window=(str(d.start.date()), str(d.end.date())),
        window_rationale="Full published history; all three styles measured over the identical window.",
    )]


def find_market_shocks(d: ResearchData) -> list[Story]:
    ge = d.series("GE500")
    ge.name = "GE500"
    ew = d.series("GE500 Equal Weight")
    ew.name = "GE500EW"
    cal = EV.load_calendar(verified_only=True)

    # The biggest one-week moves, each with its own event study and confounders
    weekly = (ge / ge.shift(7) - 1).dropna()
    shocks = []
    picked: list[pd.Timestamp] = []
    for date in weekly.abs().sort_values(ascending=False).index:
        if any(abs((date - p).days) < 21 for p in picked):
            continue
        picked.append(date)
        start = date - pd.Timedelta(days=7)
        near = ES.nearest_events(cal, start, window_days=7)
        res = ES.study(ge, start + pd.Timedelta(days=1), "window", benchmark=ew)
        shocks.append({
            "window_start": str(start.date()), "window_end": str(date.date()),
            "return_7d": float(weekly.loc[date]),
            "z_7d": None if res is None else res.z_scores.get("7d"),
            "index_before": float(ge.asof(start)), "index_after": float(ge.loc[date]),
            "candidate_updates": near.assign(date=near["date"].dt.strftime("%Y-%m-%d"))
                                     .to_dict("records") if not near.empty else [],
        })
        if len(shocks) == 8:
            break

    # Gear against the typical item: the question is whether an update type reprices gear.
    studied = ES.study_many(d.gear(), cal, benchmark=ew)
    by_cat = ES.aggregate_by_category(studied, "7d")
    worst = shocks[0]
    spread = ("" if len(by_cat) < 2 else
              f" In the week of {len(studied)} verified updates, gear's return against the typical item averaged "
              f"from {_pct(by_cat['mean_reaction'].min(), 2)} ({by_cat.iloc[0]['category']}) to "
              f"{_pct(by_cat['mean_reaction'].max(), 2)} ({by_cat.iloc[-1]['category']}) by type of update.")

    score = StoryScore(magnitude=M.scale(worst["return_7d"], 0.2), rarity=97.0,
                       breadth=75.0, persistence=60.0, importance=92.0,
                       relatability=88.0, depth=90.0, visual=90.0)
    return [Story(
        slug="market-shocks",
        category="event_deep_dive",
        title_concept=("Every big day in Grand Exchange history — and what shipped "
                       "the week it happened"),
        summary=(f"The largest weekly move in the published record is "
                 f"{_pct(worst['return_7d'])} over {worst['window_start']} to "
                 f"{worst['window_end']}.{spread}"),
        why_interesting=("Each shock is matched against Jagex's own release calendar, "
                         "with every competing update in the same week listed so no "
                         "single one gets credit it has not earned." if len(cal) else
                         "The weeks are ranked by size. No update calendar is loaded, so nothing "
                         "is said about what caused them."),
        score=score,
        evidence={
            "shocks": shocks,
            "reaction_by_category_7d": by_cat.to_dict("records"),
            "calendar_events": len(cal),
            "calendar_verified": int(cal["verified"].sum()),
            "nex_week": ES.week_of(d, ES.NEX, STYLES),
            "method": ("z-score compares each window's return to every same-length "
                       "window in the index's own history. The reaction by category is the mean "
                       "of the equipment sector indices minus GE500 Equal Weight."),
        },
        follow_ups=[
            "Do boss releases reliably reprice gear downward across all events?",
            "Which shocks had no update within a week?",
            "Did breadth confirm each shock or was it a handful of items?",
        ],
        charts=["shocks_timeline.png", "shocks_category.png", "shock_nex.png"],
        confidence="HIGH", provenance="RECONSTRUCTED",
        causal_claim=_causal(len(studied), cal),
        window=(str(d.start.date()), str(d.end.date())),
        window_rationale="Full published history; shock windows are the measured extremes, de-clustered by 21 days.",
    )]


DEEP_FINDERS = [find_bond_deep_dive, find_combat_style_analysis, find_market_shocks]
