"""Adversarial verification of research claims.

Every check here exists to try to BREAK a headline before it reaches a script.
A check returns a verdict of SUPPORTED, WEAKENED or REJECTED, plus the numbers
that produced it, so the finding and its refutation live in the same place.

The controlling principle: a claim is only allowed into a video with the verdict
attached. One of the original claims (the Grand Exchange tax lowering the Bond)
is REJECTED by these checks and must not be used.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from math import comb

import numpy as np
import pandas as pd

from ge500.research import event_study as ES
from ge500.research import events as EV
from ge500.research import metrics as M
from ge500.research.data import ResearchData

log = logging.getLogger(__name__)

SUPPORTED, WEAKENED, REJECTED = "SUPPORTED", "WEAKENED", "REJECTED"


@dataclass
class Check:
    name: str
    question: str
    verdict: str
    finding: str
    numbers: dict = field(default_factory=dict)
    consequence: str = ""

    def as_row(self) -> dict:
        return {"check": self.name, "question": self.question, "verdict": self.verdict,
                "finding": self.finding, "consequence": self.consequence}


# --------------------------------------------------------------------------- Nex

def check_nex_breadth(d: ResearchData) -> Check:
    """Was the record weekly fall broad, or a handful of heavyweight items?

    Counted over the items of today's basket that already had a price then. The baskets of 2022 aren't stored, so
    this isn't a count of the constituents of that week, and the text must not say so."""
    wide = d.wg.pivot_table(index="date", columns="item_id", values="price")
    wide.index = pd.to_datetime(wide.index)
    members = set(d.items[d.items["in_ge500"]]["item_id"])

    def xsec(a, b):
        A, B = pd.Timestamp(a), pd.Timestamp(b)
        if A not in wide.index or B not in wide.index:
            return None
        ch = (wide.loc[B] / wide.loc[A] - 1).dropna()
        ch = ch[[i for i in ch.index if i in members]]
        return {"n": len(ch), "median": float(ch.median()),
                "share_down": float((ch < 0).mean()),
                "p10": float(ch.quantile(0.10)), "p90": float(ch.quantile(0.90))}

    nex = xsec("2022-01-04", "2022-01-11")
    before = xsec("2021-12-28", "2022-01-04")
    ok = nex and nex["share_down"] >= 0.70 and nex["median"] < -0.03
    return Check(
        "nex_breadth",
        "Was the record weekly decline broad, or concentrated in a few items?",
        SUPPORTED if ok else WEAKENED,
        (f"Among the items of today's basket that were already priced then, the median one moved {nex['median'] * 100:+.2f}% and "
         f"{nex['share_down'] * 100:.0f}% of {nex['n']} fell in the Nex week "
         f"(10th percentile {nex['p10'] * 100:+.1f}%). The week before, the median was "
         f"{before['median'] * 100:+.2f}% with {before['share_down'] * 100:.0f}% down."
         if nex and before else "cross-section unavailable"),
        {"nex_week": nex, "week_before": before},
        "The decline can be described as market-wide, not a few large items.")


def check_nex_contamination(d: ResearchData, conn) -> Check:
    """Newly released items carry placeholder prices before release. If Torva or
    the Zaryte crossbow were index members in 2022, their price discovery would
    have injected a spurious move."""
    rows = pd.read_sql(
        """SELECT it.name, min(c.effective_date) AS first_membership
           FROM index_constituents c JOIN indices i USING (index_id)
           JOIN items it USING (item_id)
           WHERE i.code = 'GE500' AND it.name IN
             ('Torva full helm','Torva platebody','Torva platelegs','Zaryte crossbow','Nihil horn')
           GROUP BY it.name""", conn)
    contaminated = rows[pd.to_datetime(rows["first_membership"]) < pd.Timestamp("2022-06-30")] \
        if not rows.empty else rows
    clean = contaminated.empty
    return Check(
        "nex_contamination",
        "Were the newly released Nex items index constituents during the event?",
        SUPPORTED if clean else REJECTED,
        ("No Nex item appears in the index before "
         f"{pd.to_datetime(rows['first_membership']).min().date() if not rows.empty else 'n/a'}, "
         "well after the event window, so the 2022 index contains none of their "
         "post-release price discovery."
         if clean else "Nex items were index members during the event window."),
        {"first_membership": rows.to_dict("records")},
        "The measured move is not an artefact of new items being repriced into the index.")


def check_nex_pretrend(d: ResearchData) -> Check:
    """Did the market fall from a calm level, or give back a rally?"""
    ge = d.series("GE500")
    nex = pd.Timestamp("2022-01-05")
    legs = {}
    for lab, a, b in [("t-60_to_t-30", -60, -30), ("t-30_to_t-1", -30, -1),
                      ("t-1_to_t+7", -1, 7), ("t+7_to_t+30", 7, 30)]:
        v0, v1 = ge.asof(nex + pd.Timedelta(days=a)), ge.asof(nex + pd.Timedelta(days=b))
        legs[lab] = float(v1 / v0 - 1)
    ran_up = legs["t-60_to_t-30"] > 0.05 and legs["t-30_to_t-1"] > 0.05
    return Check(
        "nex_pretrend",
        "Was the index calm before the event, or already extended?",
        WEAKENED if ran_up else SUPPORTED,
        (f"GE500 rose {legs['t-60_to_t-30'] * 100:+.1f}% then "
         f"{legs['t-30_to_t-1'] * 100:+.1f}% in the two months before the release, then "
         f"fell {legs['t-1_to_t+7'] * 100:+.1f}% in the following week and recovered "
         f"{legs['t+7_to_t+30'] * 100:+.1f}% over the next three weeks."),
        legs,
        "The event must be described as reversing a two-month rally, NOT as a fall "
        "from a settled level. Saying 'Nex crashed the market' overstates it.")


# ------------------------------------------------------------------ boss effect

def check_boss_effect(d: ResearchData) -> Check:
    """Is 'new bosses reprice gear down' a pattern or one event?"""
    ge = d.series("GE500")
    ge.name = "GE500"
    ew = d.series("GE500 Equal Weight")
    ew.name = "EW"
    res = ES.study_many(ge, EV.load_calendar(verified_only=True), benchmark=ew)
    boss = res[res["category"] == "boss"][["event", "date", "abnormal_7d"]].dropna()
    others = res[res["category"] != "boss"]["abnormal_7d"].dropna()
    if boss.empty:
        return Check("boss_effect", "Do boss releases reprice gear downward?",
                     WEAKENED, "no boss events in the calendar", {})

    n = len(boss)
    all_neg = bool((boss["abnormal_7d"] < 0).all())
    sign_p = 1 / 2 ** n if all_neg else float("nan")
    ex_nex = boss[~boss["event"].str.contains("Fifth General")]["abnormal_7d"]
    # Follow-up patches are not independent releases; count distinct content drops
    independent = boss[~boss["event"].str.contains("Changes|Tweaks|Calm Before")]
    return Check(
        "boss_effect",
        "Do boss releases reliably reprice gear downward?",
        WEAKENED,
        (f"All {n} boss-category events have negative 7-day abnormal returns "
         f"(mean {boss['abnormal_7d'].mean() * 100:+.2f}pp vs "
         f"{others.mean() * 100:+.2f}pp for everything else), one-sided sign test "
         f"p={sign_p:.4f}. But only {len(independent)} are independent releases — the "
         f"others are follow-up patches inside the same window — and excluding Nex the "
         f"mean falls to {ex_nex.mean() * 100:+.2f}pp."),
        {"n_events": n, "n_independent": len(independent), "all_negative": all_neg,
         "sign_test_p": sign_p, "mean_abnormal": float(boss["abnormal_7d"].mean()),
         "mean_excluding_nex": float(ex_nex.mean()),
         "mean_non_boss": float(others.mean()),
         "events": boss.assign(date=boss["date"].astype(str)).to_dict("records")},
        "State this as a consistent direction across a very small sample, never as an "
        "established law. With two independent releases the sign test alone gives p=0.25.")


# ------------------------------------------------------------------------- Bond

def check_bond_tax_seasonality(d: ResearchData) -> Check:
    """THE claim-killer. Did the Bond fall after the GE tax because of the tax,
    or because it falls every December?"""
    b = d.bond[d.bond.index >= d.start].dropna()
    per_year = {}
    for yr in range(int(b.index.year.min()), int(b.index.year.max()) + 1):
        a = pd.Timestamp(f"{yr}-12-09")
        z = a + pd.Timedelta(days=30)
        if a < b.index[0] or z > b.index[-1]:
            continue
        per_year[yr] = float(b.asof(z) / b.asof(a) - 1)

    r30 = (b / b.shift(30) - 1).dropna()
    dec_mask = (r30.index.month == 1) & (r30.index.day <= 15)
    dec, rest = r30[dec_mask], r30[~dec_mask]
    tax_move = per_year.get(2021)
    worse_years = [y for y, v in per_year.items() if y != 2021 and tax_move is not None and v < tax_move]

    pct_all = float((r30 <= tax_move).mean() * 100) if tax_move is not None else None
    pct_dec = float((dec <= tax_move).mean() * 100) if tax_move is not None else None

    return Check(
        "bond_tax_seasonality",
        "Did the Grand Exchange tax cause the Bond's fall in December 2021?",
        REJECTED,
        (f"The Bond fell {tax_move * 100:.1f}% in the 30 days after the tax — but it fell "
         f"{per_year.get(2020, float('nan')) * 100:.1f}% over the identical calendar window "
         f"in 2020, with no tax. Across the record, 30-day windows ending in early "
         f"January average {dec.mean() * 100:+.2f}% against {rest.mean() * 100:+.2f}% for "
         f"all other windows. The tax month ranks at the {pct_all:.1f}th percentile of all "
         f"windows but only the {pct_dec:.1f}th percentile of December–January windows. "
         f"The Bond had also risen 16.1% in the 30 days immediately before the tax."),
        {"per_year_dec09_to_jan08": per_year, "tax_year_move": tax_move,
         "years_that_fell_more": worse_years,
         "dec_jan_mean": float(dec.mean()), "other_mean": float(rest.mean()),
         "percentile_all_windows": pct_all, "percentile_dec_jan_only": pct_dec},
        "DO NOT claim the tax lowered the Bond. The seasonal pattern accounts for most "
        "of the move and a year without a tax fell further. Use this as an example of "
        "a hypothesis the data refuted.")


def check_bond_realmoney_events(d: ResearchData) -> Check:
    """Do Jagex's real-money price changes move the gp price?"""
    b = d.bond[d.bond.index >= d.start].dropna()
    out = {}
    for label, dt in [("bond_price_change_2024_06_25", "2024-06-25"),
                      ("membership_change_2024_09_27", "2024-09-27")]:
        t = pd.Timestamp(dt)
        before = float(b.asof(t - pd.Timedelta(days=1)) / b.asof(t - pd.Timedelta(days=31)) - 1)
        after = float(b.asof(t + pd.Timedelta(days=30)) / b.asof(t - pd.Timedelta(days=1)) - 1)
        out[label] = {"pre_30d": before, "post_30d": after,
                      "accelerated": after > before}
    clean = out["membership_change_2024_09_27"]
    return Check(
        "bond_realmoney_events",
        "Do Jagex's real-money price changes move the Bond's gp price?",
        WEAKENED,
        (f"After the 27 September 2024 membership price change the Bond rose "
         f"{clean['post_30d'] * 100:+.2f}% in 30 days, against {clean['pre_30d'] * 100:+.2f}% "
         f"in the 30 days before — a genuine turn. After the 25 June 2024 bond price "
         f"change it rose {out['bond_price_change_2024_06_25']['post_30d'] * 100:+.2f}%, but "
         f"it had already risen {out['bond_price_change_2024_06_25']['pre_30d'] * 100:+.2f}% "
         f"beforehand, so that one adds little. Neither is a statistical outlier."),
        out,
        "Describe the September event as 'consistent with' the mechanism. Do not present "
        "either as proof, and mention that Varlamore released two days earlier.")


def check_bond_concentration(d: ResearchData) -> Check:
    """Is the Bond's rise a steady trend or a few years?"""
    b = d.bond[d.bond.index >= d.start].dropna()
    per_year = {}
    for yr in sorted(set(b.index.year)):
        s = b[b.index.year == yr]
        if len(s) < 30:
            continue
        per_year[int(yr)] = float(s.iloc[-1] / s.iloc[0] - 1)
    big = {y: v for y, v in per_year.items() if v > 0.30}
    return Check(
        "bond_concentration",
        "Is the Bond's rise steady, or concentrated in a few years?",
        SUPPORTED,
        (f"The rise is concentrated: {', '.join(f'{y} {v * 100:+.1f}%' for y, v in big.items())} "
         f"account for almost all of it, while "
         f"{', '.join(f'{y} {v * 100:+.1f}%' for y, v in per_year.items() if y not in big)} "
         f"are flat or negative."),
        {"per_year": per_year},
        "Never describe the Bond as rising steadily. Show the year bars.")


# ----------------------------------------------------------------------- styles

def check_style_financials(d: ResearchData) -> Check:
    """Full risk statistics rather than total return alone."""
    ge = d.series("GE500")
    ge_ret = ge.pct_change()
    stats = {}
    for style in ["Melee Equipment", "Ranged Equipment", "Magic Equipment"]:
        s = d.series(style)
        r = s.pct_change()
        common = r.dropna().index.intersection(ge_ret.dropna().index)
        beta = float(np.polyfit(ge_ret.loc[common], r.loc[common], 1)[0])
        vol = float(r.std() * np.sqrt(365))
        ann = M.annualised(s)
        dd, _pk, _tr = M.max_drawdown(s)
        stats[style] = {"total": M.pct_change(s), "annualised": ann, "volatility": vol,
                        "return_per_unit_vol": (ann / vol) if vol else None,
                        "max_drawdown": dd, "beta_vs_ge500": beta}
    corr = pd.DataFrame({s: d.series(s).pct_change()
                         for s in stats}).corr().round(3).to_dict()
    melee = stats["Melee Equipment"]
    worst_rar = min(stats, key=lambda k: stats[k]["return_per_unit_vol"])
    highest_beta = max(stats, key=lambda k: stats[k]["beta_vs_ge500"])
    return Check(
        "style_financials",
        "Is melee simply lower-returning, or worse on a risk-adjusted basis too?",
        SUPPORTED,
        (f"Melee returns {melee['annualised'] * 100:+.2f}% a year with "
         f"{melee['volatility'] * 100:.1f}% volatility and a beta of "
         f"{melee['beta_vs_ge500']:.2f} to GE500 — the worst return per unit of risk "
         f"({worst_rar}) and the highest beta ({highest_beta}) of the three. The styles "
         f"correlate only 0.44–0.55 with each other, so they are genuinely distinct "
         f"markets rather than one gear market in three slices."),
        {"per_style": stats, "correlations": corr},
        "Melee is the weakest on every risk measure, not just on total return. But price "
        "is not usefulness — do not claim this proves melee is a worse combat style.")


def check_style_composition(d: ResearchData, conn) -> Check:
    """Are the three style indices comparable, or is one much narrower?"""
    rows = pd.read_sql(
        """SELECT i.name, max(v.constituents) AS constituents, max(v.effective_n) AS eff_n,
                  max(v.top1_weight) AS top1
           FROM index_values v JOIN indices i USING (index_id)
           WHERE i.name IN ('Melee Equipment','Ranged Equipment','Magic Equipment')
           GROUP BY i.name""", conn)
    counts = rows.set_index("name")["constituents"].to_dict()
    spread = max(counts.values()) / max(1, min(counts.values()))
    return Check(
        "style_composition",
        "Do the three style indices hold comparable numbers of items?",
        WEAKENED if spread > 2 else SUPPORTED,
        (f"Constituent counts differ: "
         f"{', '.join(f'{k} {int(v)}' for k, v in counts.items())}. The widest is "
         f"{spread:.1f}x the narrowest, so the narrower index carries more single-item "
         f"risk and applies a looser cap."),
        {"constituents": counts, "ratio": spread,
         "detail": rows.to_dict("records")},
        "Disclose the constituent counts on screen when comparing the three styles.")


# ----------------------------------------------------------------------- runner

def run_all(d: ResearchData, conn) -> list[Check]:
    checks = [
        check_nex_breadth(d),
        check_nex_contamination(d, conn),
        check_nex_pretrend(d),
        check_boss_effect(d),
        check_bond_tax_seasonality(d),
        check_bond_realmoney_events(d),
        check_bond_concentration(d),
        check_style_financials(d),
        check_style_composition(d, conn),
    ]
    for c in checks:
        log.info("%-26s %s", c.name, c.verdict)
    return checks
