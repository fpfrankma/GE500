"""Adversarial verification of research claims.

Every check here exists to try to BREAK a headline before it reaches a script.
A check returns a verdict of SUPPORTED, WEAKENED or REJECTED, plus the numbers
that produced it, so the finding and its refutation live in the same place.
Every verdict follows from the numbers; none is fixed.

The controlling principle: a claim is only allowed into a video with the verdict
attached. One of the original claims (the Grand Exchange tax lowering the Bond)
is REJECTED by these checks and must not be used.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from itertools import combinations
from math import comb

import numpy as np
import pandas as pd

from ge500.analytics.index_engine import SELECTION_LOOKBACK, recommended_config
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
        "The decline can be described as market-wide, not a few large items." if ok else
        "Do not describe the decline as market-wide.")


def check_nex_contamination(d: ResearchData, conn) -> Check:
    """Newly released items carry placeholder prices before release. If Torva or
    the Zaryte crossbow were index members in 2022, their price discovery would
    have injected a spurious move.

    The baskets of 2022 aren't stored, so membership can't be looked up. But an item
    can't join before it has traded on min_trading_frac of the days in the selection
    window, and that can be checked. (A price alone says nothing: these items had a
    fixed one for months before anybody could trade them.)"""
    names = ["Torva full helm", "Torva platebody", "Torva platelegs", "Zaryte crossbow", "Nihil horn"]
    window_end = ES.NEX + pd.Timedelta(days=30)
    stored = pd.read_sql(
        """SELECT it.name, min(c.effective_date) AS first_membership
           FROM index_constituents c JOIN indices i USING (index_id)
           JOIN items it USING (item_id)
           WHERE i.code = 'GE500' AND it.name = ANY(%(names)s)
           GROUP BY it.name""", conn, params={"names": names})
    member = stored[pd.to_datetime(stored["first_membership"]) <= window_end]["name"].tolist()
    needed = math.ceil(recommended_config().min_trading_frac * SELECTION_LOOKBACK)
    first = pd.read_sql(
        """SELECT it.name, min(w.date) AS first_trade
           FROM daily_prices_weirdgloop w JOIN items it USING (item_id)
           WHERE it.name = ANY(%(names)s) AND w.volume > 0
           GROUP BY it.name""", conn, params={"names": names}).set_index("name")["first_trade"]
    first = pd.to_datetime(first)
    could_join = first + pd.Timedelta(days=needed)
    numbers = {"first_trade": {k: str(v.date()) for k, v in first.items()},
               "earliest_possible_membership": {k: str(v.date()) for k, v in could_join.items()},
               "stored_first_membership": {r.name: str(r.first_membership) for r in stored.itertuples(index=False)}}
    if member:
        verdict, finding = REJECTED, f"{', '.join(member)} were index members during the event window."
    elif first.empty:
        verdict, finding = WEAKENED, ("There is no trading history of the Nex items here, so it can't be told whether "
                                      "they were in the index.")
    elif could_join.min() > window_end:
        verdict = SUPPORTED
        finding = (f"The first trade of any Nex item is from {first.min().date()}. An item needs {needed} days with "
                   f"trade before it can join, so none could before {could_join.min().date()}, after the event window "
                   f"({window_end.date()}). The 2022 move contains none of their post-release price discovery.")
    else:
        early = could_join[could_join <= window_end].index.tolist()
        verdict = WEAKENED
        finding = (f"{', '.join(early)} had traded long enough to join the index inside the event window. The "
                   f"baskets of 2022 aren't stored, so it can't be told whether they did.")
    return Check(
        "nex_contamination",
        "Were the newly released Nex items index constituents during the event?",
        verdict, finding, numbers,
        "The measured move is not an artefact of new items being repriced into the index."
        if verdict == SUPPORTED else
        "Say that the move may partly come from new items being repriced into the index.")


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
        ("The event must be described as reversing a two-month rally, NOT as a fall "
         "from a settled level. Saying 'Nex crashed the market' overstates it." if ran_up else
         "The index was not extended before the event, so there is no rally to mention."))


# ------------------------------------------------------------------ boss effect

def _sign_p(negative: int, n: int) -> float:
    """Chance of at least this many falls among n, if a fall were as likely as a rise."""
    return sum(comb(n, k) for k in range(negative, n + 1)) / 2 ** n if n else float("nan")


def check_boss_effect(d: ResearchData) -> Check:
    """Is 'new bosses reprice gear down' a pattern or one event?

    Gear is the mean of the equipment sector indices; what it is compared with is GE500 Equal Weight, the typical
    item."""
    question = "Do boss releases reliably reprice gear downward?"
    ew = d.series("GE500 Equal Weight").rename("EW")
    res = ES.study_many(d.gear(), EV.load_calendar(verified_only=True), benchmark=ew)
    boss = res[res["category"] == "boss"][["event", "date", "return_7d", "abnormal_7d"]].dropna()
    others = res[res["category"] != "boss"]["abnormal_7d"].dropna()
    if boss.empty:
        return Check("boss_effect", question, WEAKENED,
                     "No boss events in the update calendar, so there is nothing to test this with.", {},
                     "Say nothing about bosses in general.")

    n, negative = len(boss), int((boss["abnormal_7d"] < 0).sum())
    ex_nex = boss[~boss["event"].str.contains("Fifth General")]["abnormal_7d"]
    # Follow-up patches are not independent releases; count distinct content drops
    independent = boss[~boss["event"].str.contains("Changes|Tweaks|Calm Before")]
    n_ind, neg_ind = len(independent), int((independent["abnormal_7d"] < 0).sum())
    mean, p = float(boss["abnormal_7d"].mean()), _sign_p(neg_ind, n_ind)
    mean_ex = float(ex_nex.mean()) if len(ex_nex) else None
    if mean >= 0 or negative * 2 <= n:
        verdict = REJECTED
    elif p < 0.05 and mean_ex is not None and mean_ex < 0:
        verdict = SUPPORTED
    else:
        verdict = WEAKENED
    return Check(
        "boss_effect", question, verdict,
        (f"Gear did worse than the typical item in the week of {negative} of {n} boss-category events (mean "
         f"{mean * 100:+.2f}pp" + (f" vs {others.mean() * 100:+.2f}pp for everything else" if len(others) else "")
         + f"). {n_ind} of them are independent releases, the others follow-up patches inside the same window; "
         f"{neg_ind} of those {n_ind} fell, which chance alone gives with p={p:.2f}."
         + (f" Without Nex the mean is {mean_ex * 100:+.2f}pp." if mean_ex is not None else "")),
        {"n_events": n, "n_negative": negative, "n_independent": n_ind, "n_independent_negative": neg_ind,
         "all_negative": negative == n, "sign_test_p": p, "mean_abnormal": mean,
         "mean_return": float(boss["return_7d"].mean()), "mean_excluding_nex": mean_ex,
         "mean_non_boss": float(others.mean()) if len(others) else None,
         "events": boss.assign(date=boss["date"].astype(str)).to_dict("records")},
        {REJECTED: "Do not claim that boss releases lower gear prices.",
         SUPPORTED: "State the number of releases next to the average.",
         WEAKENED: "State this as the direction in a very small sample, never as an established law. "
                   "Give the number of independent releases with it."}[verdict])


# ------------------------------------------------------------------------- Bond

def check_bond_tax_seasonality(d: ResearchData) -> Check:
    """THE claim-killer. Did the Bond fall after the GE tax because of the tax,
    or because it falls every December?"""
    question = "Did the Grand Exchange tax cause the Bond's fall in December 2021?"
    b = d.bond[d.bond.index >= d.start].dropna()
    per_year = {}
    for yr in range(int(b.index.year.min()), int(b.index.year.max()) + 1) if len(b) else ():
        a = pd.Timestamp(f"{yr}-12-09")
        z = a + pd.Timedelta(days=30)
        if a < b.index[0] or z > b.index[-1]:
            continue
        per_year[yr] = float(b.asof(z) / b.asof(a) - 1)
    tax_move = per_year.get(2021)
    if tax_move is None:
        return Check("bond_tax_seasonality", question, WEAKENED,
                     "The Bond's price around December 2021 isn't in the data, so this can't be tested.",
                     {"per_year_dec09_to_jan08": per_year}, "Say nothing about the tax and the Bond.")

    r30 = (b / b.shift(30) - 1).dropna()
    dec_mask = (r30.index.month == 1) & (r30.index.day <= 15)
    dec, rest = r30[dec_mask], r30[~dec_mask]
    worse_years = [y for y, v in per_year.items() if y != 2021 and v < tax_move]
    pct_all = float((r30 <= tax_move).mean() * 100)
    pct_dec = float((dec <= tax_move).mean() * 100)
    day_before = pd.Timestamp("2021-12-08")
    earlier = b.asof(day_before - pd.Timedelta(days=30))
    rise_before = float(b.asof(day_before) / earlier - 1) if earlier == earlier else None

    if tax_move >= 0 or worse_years or pct_dec > 10:
        verdict = REJECTED              # no fall, a deeper one without the tax, or an ordinary one for the season
    elif pct_all <= 5 and len(per_year) >= 5:
        verdict = SUPPORTED
    else:
        verdict = WEAKENED
    return Check(
        "bond_tax_seasonality", question, verdict,
        (f"The Bond moved {tax_move * 100:+.1f}% in the 30 days after the tax. "
         + (f"In {', '.join(f'{y} ({per_year[y] * 100:+.1f}%)' for y in worse_years)}, without a tax, it fell further "
            f"over the same days. " if worse_years else "In no other year did it fall further over the same days. ")
         + f"Across the record, 30-day windows ending in early "
         f"January average {dec.mean() * 100:+.2f}% against {rest.mean() * 100:+.2f}% for "
         f"all other windows. The tax month ranks at the {pct_all:.1f}th percentile of all "
         f"windows and at the {pct_dec:.1f}th percentile of December–January windows."
         + (f" In the 30 days before the tax the Bond had moved {rise_before * 100:+.1f}%."
            if rise_before is not None else "")),
        {"per_year_dec09_to_jan08": per_year, "tax_year_move": tax_move,
         "years_that_fell_more": worse_years, "move_30d_before": rise_before,
         "dec_jan_mean": float(dec.mean()), "other_mean": float(rest.mean()),
         "percentile_all_windows": pct_all, "percentile_dec_jan_only": pct_dec},
        {REJECTED: "DO NOT claim the tax lowered the Bond: the fall is no larger than the season explains. Use this as "
                   "an example of a hypothesis the data refuted.",
         SUPPORTED: "The fall is unusual even for the season. Say 'consistent with the tax', not 'caused by'.",
         WEAKENED: "Mention the seasonal comparison whenever the tax is mentioned."}[verdict])


def check_bond_realmoney_events(d: ResearchData) -> Check:
    """Do Jagex's real-money price changes move the gp price?"""
    question = "Do Jagex's real-money price changes move the Bond's gp price?"
    b = d.bond[d.bond.index >= d.start].dropna()
    windows = (b / b.shift(31) - 1).dropna()        # the same length as post_30d: the day before to 30 days after
    out = {}
    for label, dt in [("bond_price_change_2024_06_25", "2024-06-25"),
                      ("membership_change_2024_09_27", "2024-09-27")]:
        t = pd.Timestamp(dt)
        if not len(b) or t - pd.Timedelta(days=31) < b.index[0] or t + pd.Timedelta(days=30) > b.index[-1]:
            continue
        before = float(b.asof(t - pd.Timedelta(days=1)) / b.asof(t - pd.Timedelta(days=31)) - 1)
        after = float(b.asof(t + pd.Timedelta(days=30)) / b.asof(t - pd.Timedelta(days=1)) - 1)
        out[label] = {"pre_30d": before, "post_30d": after, "accelerated": after > before,
                      "turned_up": before <= 0 < after,
                      "percentile_post": float((windows <= after).mean() * 100)}
    if len(out) < 2:
        return Check("bond_realmoney_events", question, WEAKENED,
                     "The Bond's price around both 2024 price changes isn't in the data, so this can't be tested.",
                     out, "Say nothing about the real-money price changes.")

    def said(x: dict) -> str:
        return (f"{x['post_30d'] * 100:+.2f}% in the 30 days after, against {x['pre_30d'] * 100:+.2f}% in the 30 before "
                + ("— a turn" if x["turned_up"] else "— so a move that was already under way" if x["pre_30d"] > 0 < x["post_30d"]
                   else "— no rise"))
    rose = [x["post_30d"] > 0 for x in out.values()]
    outliers = [x["percentile_post"] >= 95 for x in out.values()]
    verdict = REJECTED if not any(rose) else SUPPORTED if all(outliers) and all(
        x["turned_up"] for x in out.values()) else WEAKENED
    return Check(
        "bond_realmoney_events", question, verdict,
        (f"Membership price change of 27 September 2024: {said(out['membership_change_2024_09_27'])}. Bond price change "
         f"of 25 June 2024: {said(out['bond_price_change_2024_06_25'])}. "
         f"{['Neither is', 'One is', 'Both are'][sum(outliers)]} among the top 5% of the Bond's 31-day moves."),
        out,
        {REJECTED: "Do not present the price changes as something that raised the Bond.",
         SUPPORTED: "Say 'consistent with' the mechanism, and mention that Varlamore released two days before the "
                    "September change.",
         WEAKENED: "Describe the events as 'consistent with' the mechanism at most. Do not present either as proof, and "
                   "mention that Varlamore released two days before the September change."}[verdict])


def check_bond_concentration(d: ResearchData) -> Check:
    """Is the Bond's rise a steady trend or a few years?"""
    question = "Is the Bond's rise concentrated in a few years?"
    b = d.bond[d.bond.index >= d.start].dropna()
    years = M.calendar_year_returns(b)
    per_year = {r["year"]: r["return"] for r in years.to_dict("records")
                if r["return"] is not None and int((b.index.year == r["year"]).sum()) >= 30}
    big = {y: v for y, v in per_year.items() if v > 0.30}
    rest = {y: v for y, v in per_year.items() if y not in big}
    total = sum(np.log1p(v) for v in per_year.values())
    share = float(sum(np.log1p(v) for v in big.values()) / total) if total > 0 else None
    if share is None or not big:
        verdict = REJECTED
    else:
        verdict = SUPPORTED if share >= 0.8 and len(big) <= len(per_year) / 2 else WEAKENED
    return Check(
        "bond_concentration", question, verdict,
        (f"{', '.join(f'{y} {v * 100:+.1f}%' for y, v in big.items())} account for "
         + ("more than the whole rise, because the other years together fell" if share > 1 else
            f"{share * 100:.0f}% of the whole rise (in logarithms)") + f". The other years: {', '.join(f'{y} {v * 100:+.1f}%' for y, v in rest.items())}."
         if verdict != REJECTED else
         f"No few years stand out: {', '.join(f'{y} {v * 100:+.1f}%' for y, v in per_year.items())}."),
        {"per_year": per_year, "big_years": sorted(big), "share_of_rise": share},
        "Never describe the Bond as rising steadily. Show the year bars." if verdict == SUPPORTED else
        "Do not say that a few years explain the rise.")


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
                         for s in stats}).corr().round(3)
    pairs = [float(corr.loc[x, y]) for x, y in combinations(stats, 2)]
    melee = stats["Melee Equipment"]
    worst_rar = min(stats, key=lambda k: stats[k]["return_per_unit_vol"])
    highest_beta = max(stats, key=lambda k: stats[k]["beta_vs_ge500"])
    lowest = min(stats, key=lambda k: stats[k]["annualised"])
    against = [lowest, worst_rar, highest_beta].count("Melee Equipment")
    verdict = {3: SUPPORTED, 0: REJECTED}.get(against, WEAKENED)
    return Check(
        "style_financials",
        "Is melee the weakest style, on return and on a risk-adjusted basis too?",
        verdict,
        (f"Melee returns {melee['annualised'] * 100:+.2f}% a year with "
         f"{melee['volatility'] * 100:.1f}% volatility and a beta of "
         f"{melee['beta_vs_ge500']:.2f} to GE500. Lowest return: {lowest}. Worst return per unit of risk: "
         f"{worst_rar}. Highest beta: {highest_beta}. The daily returns of the styles correlate between "
         f"{min(pairs):.2f} and {max(pairs):.2f}."),
        {"per_style": stats, "correlations": corr.to_dict(), "correlation_min": min(pairs),
         "correlation_max": max(pairs), "lowest_return": lowest, "worst_return_per_risk": worst_rar,
         "highest_beta": highest_beta},
        {SUPPORTED: "Melee is the weakest on every risk measure, not just on total return.",
         WEAKENED: "Name the measures on which melee is the weakest. It isn't on all of them.",
         REJECTED: "Do not call melee the weakest style."}[verdict]
        + " Price is not usefulness — do not claim this proves melee is a worse combat style.")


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
