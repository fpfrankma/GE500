"""Turn a verified research packet into everything needed to shoot a video.

Outputs per story:
  shooting_script.md   timestamped voice-over, on-screen action, transitions
  shot_list.csv        one row per shot: source, capture instructions, duration
  lower_thirds.csv     every number that appears on screen, with its source row
  verification.md      the due-diligence report, including refuted claims

  figures.csv          every figure of the story and its checks, one per row

Every figure in the voice-over is substituted from computed evidence. The
sentences around them are written by hand and rest on facts ("melee fell the
hardest"). CLAIMS lists those facts per script and they are checked against the
data each time: if one no longer holds, no script is written, only the reason.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from ge500.config import PROJECT_ROOT
from ge500.research import due_diligence as DD
from ge500.research import event_study as ES
from ge500.research import metrics as M
from ge500.research.data import ResearchData
from ge500.research.model import Story
from ge500.research.packet import figures

log = logging.getLogger(__name__)

SITE = "http://localhost:3000"   # replace with the public domain once deployed


@dataclass
class Beat:
    """One scripted section."""
    t: str                       # timestamp "0:00"
    title: str
    vo: str                      # word-for-word voice-over
    screen: str                  # what the viewer sees
    capture: str = ""            # how to capture it
    lower_third: str = ""        # on-screen number callout
    transition: str = "Hard cut"
    notes: str = ""
    seconds: int = 30


def _ord(n: float) -> str:
    """Ordinal for spoken script text: 1 -> 1st, 11 -> 11th, 23 -> 23rd."""
    i = int(round(n))
    if 10 <= i % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(i % 10, "th")
    return f"{i}{suffix}"


_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]


def _word(n: int) -> str:
    return _WORDS[n] if 0 <= n < len(_WORDS) else str(n)


def _years(d: ResearchData) -> str:
    """Whole years of index history, as a spoken word."""
    return _word((d.end - d.start).days // 365)


def _spoken(x: float, digits: int = 1) -> str:
    """A percentage as it is spoken: -0.068 -> 'minus 6.8 percent'."""
    return f"{'minus' if x < 0 else 'plus'} {abs(x) * 100:.{digits}f} percent"


def _list(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _boss_sentence(boss: dict) -> str:
    n, neg = boss["n_events"], boss["n_negative"]
    count = "all of them are negative" if neg == n else f"{neg} of the {n} are negative"
    other = ("" if boss["mean_non_boss"] is None else
             f", while everything else averages {_fmt(boss['mean_non_boss'], 'pct', 2)}")
    rest = " — the rest are follow-up patches inside the same window —" if boss["n_independent"] < n else ""
    without = ("" if boss["mean_excluding_nex"] is None else
               f" Without Nex the average is {_fmt(boss['mean_excluding_nex'], 'pct', 2)}.")
    return (f"Measured as gear against the typical item, boss releases average {_fmt(boss['mean_abnormal'], 'pct', 2)} over "
            f"seven days, and {count}{other}. But only {_word(boss['n_independent'])} of them "
            f"{'is a genuinely independent release' if boss['n_independent'] == 1 else 'are genuinely independent releases'}"
            f"{rest or ','} so this is a very small sample.{without}")


def _fmt(v, kind="pct", digits=1):
    if v is None:
        return "n/a"
    if kind == "pct":
        return f"{v * 100:+.{digits}f}%"
    if kind == "pct_abs":
        return f"{abs(v) * 100:.{digits}f}%"
    if kind == "gp":
        return f"{v:,.0f}"
    if kind == "gpm":
        return f"{v / 1e6:.1f}M"
    if kind == "num":
        return f"{v:,.{digits}f}"
    return str(v)


NOTES = "Put verification.md and figures.csv with the video: the site doesn't show the tests."


# ============================================================ bond beat sheet ==

def bond_beats(d: ResearchData, story: Story, checks: dict[str, DD.Check]) -> list[Beat]:
    e = story.evidence
    b = d.bond[d.bond.index >= d.start].dropna()
    conc = checks["bond_concentration"].numbers["per_year"]
    tax = checks["bond_tax_seasonality"].numbers
    rm = checks["bond_realmoney_events"].numbers
    defl = e["indices_deflated_by_bond"]
    worst = sorted(defl.items(), key=lambda kv: kv[1])[0]
    best = sorted(defl.items(), key=lambda kv: -kv[1])[0]
    mech = e["mechanics_verified"]
    ge = d.series("GE500")
    nominal = M.pct_change(ge[(ge.index >= b.index[0]) & (ge.index <= b.index[-1])])
    big = checks["bond_concentration"].numbers["big_years"]

    return [
        Beat("0:00", "Cold open", seconds=35,
             vo=(f"In {b.index[0].year}, an Old School Bond cost {_fmt(e['start_gp'], 'gp')} coins. "
                 f"Today it costs {_fmt(e['end_gp'], 'gp')}. That is {_fmt(e['total_return'])} "
                 f"in {(b.index[-1] - b.index[0]).days // 365} years. "
                 f"But that number on its own tells you almost nothing — because the "
                 f"interesting question is not what the Bond did. It is what the Bond did "
                 f"to everything else."),
             screen="Full-screen bond_price.png animating left to right. Two price labels pop in.",
             capture="charts/bond_price.png — Ken Burns push in 8%",
             lower_third=f"BOND · {_fmt(e['start_gp'], 'gp')} gp → {_fmt(e['end_gp'], 'gp')} gp · {_fmt(e['total_return'])}",
             transition="Hard cut to title card"),

        Beat("0:35", "Title + promise", seconds=20,
             vo=("I built a price index of five hundred Grand Exchange items and tracked "
                 "it back to 2019. In this video I am going to use it to do a proper "
                 "financial analysis of the single most important price in the game. "
                 "I will also show you one thing I was completely wrong about."),
             screen="GE500 wordmark title card, then homepage.",
             capture=f"Screen-record {SITE}/ — scroll from hero to sector board, 6 s",
             transition="Cut on beat"),

        Beat("0:55", "What a Bond actually is", seconds=75,
             vo=(f"First, mechanics, because half of this is misunderstood. A Bond is bought "
                 f"from Jagex with real money. It arrives tradeable. The moment you trade or "
                 f"sell it, it becomes untradeable, and making it tradeable again costs "
                 f"{mech['retradeable_fee']}. You redeem it for membership: "
                 f"{mech['redemption']}. The Grand Exchange buy limit is {mech['ge_buy_limit']}. "
                 f"And — this matters later — Bonds are exempt from the Grand Exchange tax. "
                 f"So here is the thing that makes it unique. Every tradeable Bond in the "
                 f"game was created by somebody paying cash. Its supply curve sits partly "
                 f"outside RuneScape. Nothing else on the Grand Exchange works that way."),
             screen="Clean animated table of the five mechanics, one row at a time.",
             capture="Build in your editor. Cite: OSRS Wiki, 'Old school bond'.",
             lower_third="Source: OSRS Wiki — Old school bond",
             notes="Do NOT show Jagex artwork. Use original iconography.",
             transition="Wipe left into chart"),

        Beat("2:10", "The rise is not a trend", seconds=70,
             vo=(f"Now the price. If you only look at the endpoints you would call this "
                 f"steady inflation. It is not. Year by year: "
                 f"{', '.join(f'{y}, {v * 100:+.0f} percent' for y, v in list(conc.items())[:4])}. "
                 f"Then {', '.join(f'{y}, {v * 100:+.0f}' for y, v in list(conc.items())[4:])}. "
                 f"Almost the entire move is {_word(len(big))} years — {_list([str(y) for y in big])} — and the "
                 f"most recent year is negative. Any story that treats this as a smooth "
                 f"decline in the value of gold is wrong on its face."),
             screen="bond_yearly.png bar chart, bars appearing left to right.",
             capture="charts/bond_yearly.png",
             lower_third=" · ".join(f"{y} {_fmt(conc[y])}" for y in [*big, max(conc)]),
             transition="Cut"),

        Beat("3:20", "The hypothesis I had", seconds=60,
             vo=("Here is where I have to be honest with you, because this is the part "
                 "of the video I nearly got wrong. In December 2021 Jagex added a one "
                 "percent tax to every Grand Exchange sale, plus an item sink that buys "
                 "high-value items and deletes them. That removes gold from the game. "
                 "If gold gets scarcer, each coin should buy more, and the Bond should "
                 "cost fewer coins. I looked at the data, and in the thirty days after "
                 f"the tax the Bond fell {_fmt(abs(tax['tax_year_move']), 'pct_abs')}. "
                 f"Only {_fmt(tax['percentile_all_windows'] / 100, 'pct_abs', 0)} of all the thirty-day stretches "
                 "in its history were as bad. It fit perfectly."),
             screen="bond_events.png with the GE-tax line highlighted, others dimmed.",
             capture="charts/bond_events.png — isolate the blue line",
             lower_third=f"After GE tax: {_fmt(tax['tax_year_move'])} in 30 days",
             notes="Deliberately let the viewer believe this for ~40 seconds.",
             transition="Beat of silence, then hard cut to black"),

        Beat("4:20", "…and why it is wrong", seconds=85,
             vo=(f"Except it is not true. Look at the same calendar window in other years. "
                 f"December ninth to January eighth, every year I have data for: "
                 f"{', '.join(f'{y}, {v * 100:+.0f} percent' for y, v in tax['per_year_dec09_to_jan08'].items())}. "
                 f"In 2020 — with no tax, no item sink, nothing — the Bond fell "
                 f"{_fmt(abs(tax['per_year_dec09_to_jan08'].get(2020)), 'pct_abs')}. That is "
                 f"more than it fell in the year of the tax. Across the whole record, "
                 f"thirty-day windows ending in early January average "
                 f"{_fmt(tax['dec_jan_mean'])}, against {_fmt(tax['other_mean'])} for every "
                 f"other window. The Bond falls most Decembers. And it had risen "
                 f"{_fmt(tax['move_30d_before'], 'pct_abs', 0)} in the month right before the tax, so part of that drop was "
                 f"just giving back a spike. So: the tax month looks extreme against all "
                 f"windows, at the {_ord(max(1, round(tax['percentile_all_windows'])))} percentile. Against "
                 f"December windows only, it is the {_ord(max(1, round(tax['percentile_dec_jan_only'])))}. "
                 f"That is not an outlier. That is a Tuesday in December. I cannot tell you "
                 f"the tax moved the Bond, and neither can anyone else with this data."),
             screen="Bar chart of Dec-9→Jan-8 return by year; 2020 bar flashes red, taller than 2021.",
             capture="Build from figures.csv, source bond_tax_seasonality, rows per_year_dec09_to_jan08",
             lower_third=f"2020 (no tax): {_fmt(tax['per_year_dec09_to_jan08'].get(2020))} · 2021 (tax): {_fmt(tax['tax_year_move'])}",
             notes="This is the credibility beat of the whole channel. Do not soften it.",
             transition="Cut"),

        Beat("5:45", "What does move it", seconds=70,
             vo=(f"So what does move the Bond? Jagex's own pricing. On the twenty-seventh "
                 f"of September 2024 the real-money price of membership changed. In the "
                 f"thirty days before that date the Bond was "
                 f"{_fmt(rm['membership_change_2024_09_27']['pre_30d'])}. In the thirty days "
                 f"after, {_fmt(rm['membership_change_2024_09_27']['post_30d'])}. That is a "
                 f"genuine turn, and the mechanism is simple: if a Bond costs its buyer "
                 f"more cash, fewer get bought, fewer reach the Grand Exchange, and the "
                 f"gold price rises. I will still not call it proof — Varlamore released two "
                 f"days earlier, and neither event is a statistical outlier — but it is the "
                 f"cleanest link in this dataset."),
             screen="bond_events.png, green and red event lines, with the ±30-day annotation.",
             capture="charts/bond_events.png",
             lower_third=(f"Membership price change 27 Sep 2024: {_fmt(rm['membership_change_2024_09_27']['pre_30d'])} before → "
                          f"{_fmt(rm['membership_change_2024_09_27']['post_30d'])} after"),
             transition="Cut to the payoff chart"),

        Beat("6:55", "The payoff: priced in Bonds", seconds=90,
             vo=(f"Now the part that actually matters. Stop measuring the game in gold and "
                 f"start measuring it in Bonds. From {b.index[0]:%B %Y} to {b.index[-1]:%B %Y}, my broad index in gold is "
                 f"{'down' if nominal < 0 else 'up'} "
                 f"{_fmt(abs(nominal), 'pct_abs')} — and here "
                 f"it is priced in Bonds. Every single published index I track lost ground "
                 f"against the Bond. GE500 is {_fmt(defl.get('GE500'))}. Melee equipment is "
                 f"{_fmt(defl.get('Melee Equipment'))}. And the best performer in the entire "
                 f"game in gold terms, {best[0]}, is still {_fmt(best[1])} once you price it "
                 f"in Bonds. Not one index I publish held its value. If your "
                 f"bank has been sitting still since 2019, it has not been sitting still. It "
                 f"has been melting."),
             screen="bond_real_terms.png — nominal line, then the deflated line drops in beneath.",
             capture="charts/bond_real_terms.png; hold on the gap",
             lower_third=f"Priced in Bonds — GE500 {_fmt(defl.get('GE500'))} · best sector {_fmt(best[1])}",
             transition="Slow fade"),

        Beat("8:25", "Real money and the part we cannot see", seconds=80,
             vo=("One more force, and I want to be careful here. There is a black market "
                 "for gold. It is against the game's rules, accounts get banned for it, and "
                 "I am not going to point you at it. But it matters economically for one "
                 "reason: it is a substitute for the Bond. Anyone who wants gold for cash "
                 "either buys a Bond and sells it, or breaks the rules. That means the "
                 "illegal market puts a ceiling on what the legitimate route can charge, "
                 "and enforcement against it should push demand back toward Bonds. Here is "
                 "the honest bit: I have no data on it. None. I measure the Grand Exchange, "
                 "and the black market is not on the Grand Exchange. So I can tell you it "
                 "is a real force acting on this price, and I can tell you I cannot "
                 "measure it. Anyone who gives you a number for it is guessing."),
             screen="Original diagram: 'CASH → Bond → GE' solid arrows; 'CASH → ??? → gold' dashed, greyed, marked UNOBSERVED.",
             capture="Build in editor. No external footage, no site names, no prices.",
             lower_third="Not measurable from Grand Exchange data",
             notes="LEGAL/SAFETY: do not name marketplaces, quote gold prices, or explain "
                   "any process. Keep it at the level of economic substitution.",
             transition="Cut"),

        Beat("9:45", "Limitations", seconds=55,
             vo=("Before I let you go, the caveats, because you should not trust a channel "
                 "that does not give them. The Bond is not an exchange rate — Jagex sets "
                 "its cash price, redemption is one-way, and you cannot sell it back for "
                 "money. Its gold price mixes demand for membership with the supply of "
                 "gold, so a rising Bond does not by itself prove inflation. And all of my "
                 "history before September 2026 is reconstructed from items that still "
                 "exist today, so anything delisted since is invisible to me."),
             screen=f"Screen-record {SITE}/methodology — scroll the provenance and limitations sections.",
             capture=f"{SITE}/methodology#limitations — full-width, slow scroll",
             lower_third="Full methodology: ge500 /methodology",
             transition="Cut"),

        Beat("10:40", "Close", seconds=35,
             vo=(f"The Bond went up {_fmt(e['total_return'], 0)}. The tax did not do it. "
                 f"December does some of it. Jagex's pricing does some of it. And a market "
                 f"I cannot see does the rest. The prices and index levels are on the site, with their "
                 f"definitions. The tests, including the claim I had to throw away, are in the notes "
                 f"below the video."),
             notes=NOTES,
             screen=f"{SITE}/macro/bond, then wordmark end card.",
             capture=f"Screen-record {SITE}/macro/bond top section",
             transition="Fade to end card"),
    ]


# ========================================================== combat beat sheet ==

def combat_beats(d: ResearchData, story: Story, checks: dict[str, DD.Check]) -> list[Beat]:
    e = story.evidence
    ps = e["per_style"]
    fin = checks["style_financials"].numbers["per_style"]
    comp = checks["style_composition"].numbers["constituents"]
    deepest = min(fin, key=lambda k: fin[k]["max_drawdown"])
    corr = [checks["style_financials"].numbers[f"correlation_{k}"] for k in ("min", "max")]
    nex = e["nex_week"]
    breadth = checks["nex_breadth"].numbers["nex_week"]
    pre = checks["nex_pretrend"].numbers
    boss = checks["boss_effect"].numbers

    return [
        Beat("0:00", "Cold open", seconds=35,
             vo=(f"Melee gear, ranged gear and magic gear. Same game, same {_years(d)} years, "
                 f"same index methodology. Melee: {_fmt(ps['Melee Equipment']['total_return'])}. "
                 f"Ranged: {_fmt(ps['Ranged Equipment']['total_return'])}. Magic: "
                 f"{_fmt(ps['Magic Equipment']['total_return'])}. {e['spread_pp']:.0f} points of "
                 f"difference between the best and the worst."),
             screen="styles_longrun.png, three lines drawing in simultaneously.",
             capture="charts/styles_longrun.png",
             lower_third=f"MELEE {_fmt(ps['Melee Equipment']['total_return'],0)} · RANGED {_fmt(ps['Ranged Equipment']['total_return'],0)} · MAGIC {_fmt(ps['Magic Equipment']['total_return'],0)}",
             transition="Hard cut"),

        Beat("0:35", "What is in each index", seconds=60,
             vo=(f"Quick definitions so you can argue with me properly. Each index holds "
                 f"the weapons and body armour built for that style. Jewellery, capes, "
                 f"boots, gloves and shields are in a separate bucket, because their demand "
                 f"is not style-specific. Constituent counts are not equal — melee holds "
                 f"{int(comp['Melee Equipment'])}, magic {int(comp['Magic Equipment'])}, "
                 f"ranged {int(comp['Ranged Equipment'])} — so the narrower indices carry "
                 f"more single-item risk. I am telling you that up front rather than "
                 f"burying it."),
             screen="Three-column table of what each index holds + constituent counts.",
             capture=f"Screen-record {SITE}/sector/melee-equipment header + constituent table",
             lower_third=f"Constituents — Melee {int(comp['Melee Equipment'])} · Magic {int(comp['Magic Equipment'])} · Ranged {int(comp['Ranged Equipment'])}",
             transition="Wipe"),

        Beat("1:35", "The risk numbers", seconds=75,
             vo=(f"Total return is the lazy measure, so here is the real financial picture. "
                 f"Annualised, melee returns {_fmt(fin['Melee Equipment']['annualised'], 'pct', 2)} "
                 f"a year with {_fmt(fin['Melee Equipment']['volatility'], 'pct_abs', 1)} volatility. "
                 f"Ranged returns {_fmt(fin['Ranged Equipment']['annualised'], 'pct', 2)} on "
                 f"{_fmt(fin['Ranged Equipment']['volatility'], 'pct_abs', 1)}. Magic, "
                 f"{_fmt(fin['Magic Equipment']['annualised'], 'pct', 2)} on "
                 f"{_fmt(fin['Magic Equipment']['volatility'], 'pct_abs', 1)}. So melee is not "
                 f"just lower-returning — it has the worst return for the risk it takes. "
                 f"Its beta to the broad index is "
                 f"{fin['Melee Equipment']['beta_vs_ge500']:.2f}, the highest of the three, "
                 f"so it follows the broad market the most. The deepest "
                 f"drawdown of the three is {deepest.split()[0].lower()}'s, at "
                 f"{_fmt(fin[deepest]['max_drawdown'])}."),
             screen="Animated stats table: return, volatility, return-per-unit-risk, beta, max drawdown.",
             capture="Build from figures.csv, source style_financials, rows per_style",
             lower_third=(f"Melee: highest beta {fin['Melee Equipment']['beta_vs_ge500']:.2f} · worst return/risk "
                          f"{fin['Melee Equipment']['return_per_unit_vol']:.2f} · drawdown "
                          f"{_fmt(fin['Melee Equipment']['max_drawdown'])}"),
             transition="Cut"),

        Beat("2:50", "They are not one market", seconds=45,
             vo=("You might assume these three move together as 'gear'. They do not. Their "
                 f"daily returns correlate between {corr[0]:.2f} and {corr[1]:.2f} — high enough that a bad "
                 "week hits everything, low enough that they genuinely are three separate "
                 "markets. That is what makes the next part possible."),
             screen="3x3 correlation matrix, values fading in.",
             capture="Build from figures.csv, source style_financials, rows correlations",
             lower_third=f"Style correlations: {corr[0]:.2f} – {corr[1]:.2f}",
             transition="Cut to black, 0.5 s hold"),

        Beat("3:35", "The natural experiment", seconds=100,
             vo=(f"On the fifth of January 2022, Jagex released Nex. Nex dropped a new tier "
                 f"of high-end equipment — including the Zaryte crossbow, a ranged "
                 f"best-in-slot. Before I show you the result, note that I could predict the "
                 f"direction from the drop table alone: a big new supply of ranged gear "
                 f"should hurt ranged least, because the new item is the thing people want. "
                 f"Here is the following week. Melee, "
                 f"{_fmt(nex['Melee Equipment']['return_7d'])}. Magic, "
                 f"{_fmt(nex['Magic Equipment']['return_7d'])}. Ranged — {_fmt(nex['Ranged Equipment']['return_7d'])}. "
                 f"Ranged barely moved. Against the typical item, ranged was "
                 f"actually {_spoken(nex['Ranged Equipment']['abnormal_7d']).replace('percent', 'points')}. The style that "
                 f"got the new weapon was the style that held up."),
             screen="shock_nex.png. Pause on day 0. Let melee/magic drop, then ranged line highlighted.",
             capture="charts/shock_nex.png — hold 3 s at day 0 before revealing",
             lower_third=(f"Nex week — Melee {_fmt(nex['Melee Equipment']['return_7d'])} · Magic "
                          f"{_fmt(nex['Magic Equipment']['return_7d'])} · Ranged {_fmt(nex['Ranged Equipment']['return_7d'])}"),
             notes="This is the best 15 seconds in the video. Give it room.",
             transition="Cut"),

        Beat("5:15", "Was it broad, or a few items?", seconds=60,
             vo=(f"And before you say that is one index doing something strange — I checked "
                 f"the whole cross-section. In that week the median item of today's basket fell "
                 f"{_fmt(breadth['median'], 'pct', 2)}, and "
                 f"{breadth['share_down'] * 100:.0f} percent of the {breadth['n']} that already traded then "
                 f"were down. The tenth percentile item fell "
                 f"{_fmt(breadth['p10'], 'pct', 0)}. This was not three items dragging an "
                 f"index. This was most of the market."),
             screen="Histogram of item returns for the Nex week, median line marked.",
             capture="Build from figures.csv, source nex_breadth, rows nex_week",
             lower_third=f"{breadth['share_down'] * 100:.0f}% of {breadth['n']} items fell",
             transition="Cut"),

        Beat("6:15", "The honest complication", seconds=70,
             vo=(f"Now the part most videos would leave out. The market did not fall from a "
                 f"standing start. In the two months before Nex, my index rose "
                 f"{_fmt(pre['t-60_to_t-30'], 'pct', 0)} and then "
                 f"{_fmt(pre['t-30_to_t-1'], 'pct', 0)}. It was already extended. Then it "
                 f"fell {_fmt(pre['t-1_to_t+7'], 'pct', 0)} in a week and recovered "
                 f"{_fmt(pre['t+7_to_t+30'], 'pct', 0)} over the next three. So the accurate "
                 f"sentence is not 'Nex crashed the market'. It is: the largest weekly "
                 f"decline on record began the day after Nex, and it reversed a two-month "
                 f"rally. Those are different claims and only one of them is supported."),
             screen="Wide GE500 chart, Nov 2021 – Mar 2022, run-up shaded green, fall shaded red.",
             capture=f"{SITE}/indices/ge500 chart, or charts/shocks_timeline.png cropped",
             lower_third=(f"Run-up {_fmt(pre['t-60_to_t-30'], 'pct', 0)} then {_fmt(pre['t-30_to_t-1'], 'pct', 0)} · fall "
                          f"{_fmt(pre['t-1_to_t+7'])} · recovery {_fmt(pre['t+7_to_t+30'])}"),
             transition="Cut"),

        # nothing to say about bosses without a calendar that has some
        *([
            Beat("7:25", "Does it generalise?", seconds=70,
                 vo=(f"So does every boss release do this? I tested it. {_boss_sentence(boss)} "
                     f"I would not publish it as a law."),
                 screen="shocks_category.png with sample sizes visible on each bar.",
                 capture="charts/shocks_category.png",
                 lower_third=f"Boss releases: {_fmt(boss['mean_abnormal'],'pct',2)} abnormal · n={boss['n_independent']} independent",
                 transition="Cut"),
        ] if "mean_abnormal" in boss else []),

        Beat("8:35", "What this does NOT prove", seconds=60,
             vo=("Last thing, and it is the most important. None of this proves melee is a "
                 "worse combat style. Price is not usefulness. A cheap item can be "
                 "excellent, and supply moves prices as much as demand does. What I can say "
                 "is narrower and still interesting: the market pays less for melee gear "
                 f"than it did {_years(d)} years ago while the other two did better, and in the week of the "
                 "biggest release in this record melee took the biggest hit. To turn that into a claim about "
                 "gameplay you would need usage data — kill counts, drop logs — and I do not "
                 "have it. If you do, I would genuinely like it."),
             screen="Side-by-side: 'WHAT THE DATA SHOWS' vs 'WHAT IT DOES NOT'.",
             capture="Build in editor",
             transition="Fade"),

        Beat("9:35", "Close", seconds=30,
             vo=(f"Three styles, one index, {_years(d)} years. The index levels are on the site with their "
                 "definitions. The tests, including the parts that undercut my own argument, are in the "
                 "notes below the video."),
             notes=NOTES,
             screen=f"{SITE}/sector/melee-equipment then end card.",
             capture=f"Screen-record {SITE}/sector/melee-equipment",
             transition="End card"),
    ]


# =========================================================== shocks beat sheet ==

def shocks_beats(d: ResearchData, story: Story, checks: dict[str, DD.Check]) -> list[Beat]:
    e = story.evidence
    shocks = e["shocks"]
    worst = shocks[0]
    breadth = checks["nex_breadth"].numbers["nex_week"]
    pre = checks["nex_pretrend"].numbers
    boss = checks["boss_effect"].numbers

    nex = e["nex_week"]
    rebuilt = sum(d.tier_for("GE500", pd.Timestamp(s["window_start"]), pd.Timestamp(s["window_end"])) != "OBSERVED"
                  for s in shocks)
    countdown = "\n".join(
        f"  {i}. {s['window_start']} → {s['window_end']}: {s['return_7d'] * 100:+.2f}%"
        for i, s in enumerate(shocks[:8], start=1))

    return [
        Beat("0:00", "Cold open", seconds=30,
             vo=(f"This is the single worst week in Grand Exchange history. Five hundred "
                 f"items, one week, {_fmt(worst['return_7d'], 'pct', 1)}. It started the day "
                 f"after Jagex released a boss. I ranked every week since 2019 — here are "
                 f"the eight that mattered, and what shipped alongside them."),
             screen="shocks_timeline.png with the worst window flashing.",
             capture="charts/shocks_timeline.png",
             lower_third=f"Worst week: {_fmt(worst['return_7d'])} · {worst['window_start']} → {worst['window_end']}",
             transition="Hard cut"),

        Beat("0:30", "How to read a 'big week'", seconds=65,
             vo=("Two things first. This is an index of five hundred items weighted by how "
                 "much trading value flows through them, so a big move means real money "
                 "moved, not that one rare item ticked. And I score every week against the "
                 "index's own history — a z-score — so 'extreme' means extreme for this "
                 f"market, not extreme in the abstract. The worst week scores {_spoken(worst['z_7d'] / 100).removesuffix(' percent')}. "
                 "In a normal distribution that is a once-in-a-very-long-time event."),
             screen="Distribution of weekly returns with the Nex week marked far in the tail.",
             capture="Build from index_values weekly returns",
             lower_third=f"z = {worst['z_7d']:.2f} · largest weekly move on record",
             transition="Cut"),

        Beat("1:35", "The countdown", seconds=210,
             vo=("Counting down. For each one I will show the move, and then every verified "
                 "Jagex update within seven days — including the ones that make attribution "
                 "messy. I am reading these off the wiki's own update list, not from memory."),
             screen="Eight cards, one per shock, each with date, move, z, and the update list.",
             capture="Build cards from figures.csv, source story, rows shocks.1 to shocks.8; hold 20-25 s each",
             lower_third="Each card: its dates, move and z from figures.csv",
             notes=f"Countdown order:\n{countdown}",
             transition="Card-to-card slide"),

        Beat("5:05", "Number one, in detail", seconds=110,
             vo=(f"Number one deserves its own section. Nex, fifth of January 2022. The "
                 f"index fell {_fmt(worst['return_7d'], 'pct', 1)} in seven days. The median "
                 f"constituent fell {_fmt(breadth['median'], 'pct', 1)} and "
                 f"{breadth['share_down'] * 100:.0f} percent of the market was down, so this "
                 f"was broad. Nex introduced a new tier of high-end gear, and the styles "
                 f"split the way the drop table predicts — melee fell "
                 f"{_fmt(nex['Melee Equipment']['return_7d'], 'pct_abs')} and magic "
                 f"{_fmt(nex['Magic Equipment']['return_7d'], 'pct_abs')} while ranged, which received the new "
                 f"best-in-slot crossbow, barely moved. But: the market had risen "
                 f"{_fmt(pre['t-60_to_t-30'], 'pct', 0)} and {_fmt(pre['t-30_to_t-1'], 'pct', 0)} "
                 f"in the two months before, and it recovered "
                 f"{_fmt(pre['t+7_to_t+30'], 'pct', 0)} in the three weeks after. So this is a "
                 f"violent reversal of a rally, not a permanent repricing."),
             screen="shock_nex.png, then the run-up context chart.",
             capture="charts/shock_nex.png",
             lower_third=f"{breadth['share_down'] * 100:.0f}% of items down · median {_fmt(breadth['median'],'pct',1)}",
             transition="Cut"),

        # nothing to say about bosses without a calendar that has some
        *([
            Beat("6:55", "The general rule, tested", seconds=75,
                 vo=(f"Then the obvious question: does every boss do this? {_boss_sentence(boss)} "
                     f"Treat it as a working hypothesis, not a rule."),
                 screen="shocks_category.png.",
                 capture="charts/shocks_category.png",
                 lower_third=f"n={boss['n_independent']} independent releases — treat with caution",
                 transition="Cut"),
        ] if "mean_abnormal" in boss else []),

        Beat("8:10", "The weeks with no update", seconds=60,
             vo=("Now the part I find most interesting. Some of the biggest weeks have no "
                 "update near them at all. Markets move for reasons that never appear in a "
                 "changelog — a popular video, a meta shift, a bot ban wave, or simply "
                 "everyone deciding to sell at once. If you only ever explain markets with "
                 "patch notes, you will explain the wrong half."),
             screen="Highlight the shock cards whose update column reads 'no update within 7 days'.",
             capture="From figures.csv, source story: the shocks without candidate_updates rows",
             transition="Cut"),

        Beat("9:10", "Caveats", seconds=55,
             vo=("Caveats. These windows were picked because they are extreme, so of course "
                 "they look extreme — the category averages are the fair test, not the "
                 "countdown. Several windows contain more than one update and I am not "
                 "going to pretend I can separate them. The index is turnover-weighted, so "
                 "heavyweight items move it more. And "
                 f"{'all' if rebuilt == len(shocks) else _word(rebuilt)} of these weeks "
                 f"{'is' if rebuilt == 1 else 'are'} reconstructed history: my own collector only started later."),
             screen=f"Screen-record {SITE}/methodology#provenance.",
             capture=f"{SITE}/methodology#provenance",
             transition="Cut"),

        Beat("10:05", "Close", seconds=30,
             vo=(f"Eight weeks, {_years(d)} years, one index. Every update date verified against the wiki, the "
                 "index levels on the site, every other update of those weeks in the notes below the video."),
             notes=NOTES,
             screen=f"{SITE}/indices/ge500 then end card.",
             capture=f"Screen-record {SITE}/indices/ge500",
             transition="End card"),
    ]


BEAT_SHEETS = {
    "bond-financial-analysis": bond_beats,
    "combat-style-analysis": combat_beats,
    "market-shocks": shocks_beats,
}


# ============================================ what the fixed sentences rest on ==

def _nex_claims(nex: dict, checks: dict[str, DD.Check]) -> list:
    pre = checks["nex_pretrend"].numbers
    return [
        ("in the Nex week melee and magic gear fell by more than 5% and ranged by less than 5%, ranged beating the "
         "typical item", lambda: max(nex["Melee Equipment"]["return_7d"], nex["Magic Equipment"]["return_7d"]) < -0.05
         < nex["Ranged Equipment"]["return_7d"] and nex["Ranged Equipment"]["abnormal_7d"] > 0),
        ("the fall in the Nex week was broad", lambda: checks["nex_breadth"].verdict == DD.SUPPORTED),
        ("the market rose in both months before Nex, fell in that week and recovered some of it in the next three",
         lambda: min(pre["t-60_to_t-30"], pre["t-30_to_t-1"], pre["t+7_to_t+30"]) > 0 > pre["t-1_to_t+7"]),
    ]


def bond_claims(d: ResearchData, story: Story, checks: dict[str, DD.Check]) -> list:
    tax, rm = checks["bond_tax_seasonality"], checks["bond_realmoney_events"].numbers
    years = tax.numbers.get("per_year_dec09_to_jan08", {})
    per_year = checks["bond_concentration"].numbers["per_year"]
    member = rm.get("membership_change_2024_09_27", {})
    return [
        ("the Bond rose over the whole period", lambda: story.evidence["total_return"] > 0),
        ("a few years explain its rise and the latest year is negative",
         lambda: checks["bond_concentration"].verdict == DD.SUPPORTED and per_year[max(per_year)] < 0),
        ("the tax explanation is rejected by its check", lambda: tax.verdict == DD.REJECTED),
        ("the Bond fell after the tax, further in 2020 without it, and in most years over the same days",
         lambda: years[2020] < years[2021] < 0 and sum(v < 0 for v in years.values()) * 2 > len(years)),
        ("the month after the tax is among the worst 10% of all months",
         lambda: tax.numbers["percentile_all_windows"] <= 10),
        ("the Bond had risen by more than 5% in the month before the tax", lambda: tax.numbers["move_30d_before"] > 0.05),
        ("the Bond turned from falling to rising at the membership price change", lambda: member["turned_up"]),
        ("neither 2024 price change was followed by an unusual move",
         lambda: len(rm) == 2 and all(5 < x["percentile_post"] < 95 for x in rm.values())),
        ("every published index lost ground against the Bond",
         lambda: max(story.evidence["indices_deflated_by_bond"].values()) < 0),
    ]


def combat_claims(d: ResearchData, story: Story, checks: dict[str, DD.Check]) -> list:
    fin = checks["style_financials"].numbers
    melee = "Melee Equipment"
    total = {k: v["total_return"] for k, v in story.evidence["per_style"].items()}
    return [
        ("melee has the lowest return, the worst return for its risk and the highest beta",
         lambda: checks["style_financials"].verdict == DD.SUPPORTED),
        ("melee has the lowest total return, below zero, and the others did better",
         lambda: min(total, key=total.get) == melee and total[melee] < 0),
        ("the styles are correlated, but not closely (0.2 to 0.8)",
         lambda: 0.2 <= fin["correlation_min"] and fin["correlation_max"] <= 0.8),
        *_nex_claims(story.evidence["nex_week"], checks),
        ("melee fell the most in the Nex week",
         lambda: min(story.evidence["nex_week"], key=lambda k: story.evidence["nex_week"][k]["return_7d"]) == melee),
        ("the largest weekly fall on record began the day after Nex", lambda: ES.worst_week_began_after_nex(d.series("GE500"))),
    ]


def shocks_claims(d: ResearchData, story: Story, checks: dict[str, DD.Check]) -> list:
    shocks = story.evidence["shocks"]
    return [
        ("an update calendar with checked dates is loaded", lambda: story.evidence["calendar_verified"] > 0),
        ("there are eight separate weeks to rank", lambda: len(shocks) == 8),
        ("the largest weekly fall on record began the day after Nex", lambda: ES.worst_week_began_after_nex(d.series("GE500"))),
        ("the worst week is more than five standard deviations out", lambda: shocks[0]["z_7d"] < -5),
        *_nex_claims(story.evidence["nex_week"], checks),
        ("at least two of the eight weeks have no update near them",
         lambda: sum(not s["candidate_updates"] for s in shocks) >= 2),
    ]


CLAIMS = {
    "bond-financial-analysis": bond_claims,
    "combat-style-analysis": combat_claims,
    "market-shocks": shocks_claims,
}


class ClaimsNotMet(ValueError):
    """The data no longer supports what a script says in fixed words."""


def unmet(d: ResearchData, story: Story, checks: dict[str, DD.Check]) -> list[str]:
    """The facts a script rests on that the data doesn't show, also when it can't be told."""
    out = []
    for text, holds in CLAIMS[story.slug](d, story, checks):
        try:
            ok = bool(holds())
        except (KeyError, TypeError, IndexError, ValueError):       # a figure is missing
            ok = False
        if not ok:
            out.append(text)
    return out


# ================================================================== rendering ==

def render(d: ResearchData, story: Story, checks: list[DD.Check],
           out_dir: Path) -> Path:
    by_name = {c.name: c for c in checks}
    out_dir.mkdir(parents=True, exist_ok=True)
    figures(story, checks).to_csv(out_dir / "figures.csv", index=False)
    missing = unmet(d, story, by_name)
    (out_dir / "verification.md").write_text(_verification(story, checks, missing), encoding="utf-8")
    if missing:
        listed = "\n".join(f"- {m}" for m in missing)
        # Also over a script from an earlier run: it says the same things.
        (out_dir / "shooting_script.md").write_text(
            f"# No shooting script — {story.title_concept}\n\nThe script says these things in fixed words, and the data "
            f"doesn't show them:\n\n{listed}\n", encoding="utf-8")
        raise ClaimsNotMet(f"no script for {story.slug}: the data doesn't show what it says:\n{listed}")
    beats = BEAT_SHEETS[story.slug](d, story, by_name)

    total = sum(b.seconds for b in beats)
    body = [
        f"# Shooting script — {story.title_concept}",
        f"\n**Runtime target:** {total // 60}:{total % 60:02d} · **Beats:** {len(beats)} · "
        f"**Story score:** {story.score.total}/100",
        "\nEvery figure in the voice-over is computed from the data; look it up in `figures.csv` or "
        "`numbers.csv`. Do not edit numbers by hand: all files here are written anew each time.",
        "\n**Before shooting, read `verification.md`.** It lists which claims survived "
        "adversarial testing and which did not.",
        "\n---\n",
    ]
    rows = []
    thirds = []
    for i, b in enumerate(beats):
        body.append(f"""## {b.t} — {b.title}  _({b.seconds}s)_

**VOICE-OVER**

> {b.vo}

**ON SCREEN.** {b.screen}

**CAPTURE.** {b.capture or "—"}

**LOWER THIRD.** {b.lower_third or "—"}

**TRANSITION OUT.** {b.transition}
{f"**NOTES.** {b.notes}" if b.notes else ""}

---
""")
        rows.append({"order": i + 1, "timestamp": b.t, "beat": b.title,
                     "seconds": b.seconds, "screen": b.screen,
                     "capture": b.capture, "transition": b.transition,
                     "notes": b.notes})
        if b.lower_third:
            thirds.append({"timestamp": b.t, "beat": b.title, "text": b.lower_third})

    (out_dir / "shooting_script.md").write_text("\n".join(body), encoding="utf-8")
    pd.DataFrame(rows).to_csv(out_dir / "shot_list.csv", index=False)
    pd.DataFrame(thirds).to_csv(out_dir / "lower_thirds.csv", index=False)
    log.info("production files written to %s (%d beats, %d:%02d)",
             out_dir, len(beats), total // 60, total % 60)
    return out_dir


def _verification(story: Story, checks: list[DD.Check], missing: list[str] = ()) -> str:
    rejected = [c for c in checks if c.verdict == DD.REJECTED]
    weakened = [c for c in checks if c.verdict == DD.WEAKENED]
    supported = [c for c in checks if c.verdict == DD.SUPPORTED]

    def block(c: DD.Check) -> str:
        return (f"### [{c.verdict}] {c.name}\n\n"
                f"**Question.** {c.question}\n\n"
                f"**Finding.** {c.finding}\n\n"
                f"**What this means for the script.** {c.consequence}\n")

    return f"""# Verification report — {story.title_concept}

Each check below was written to try to break a claim, not to confirm it. Read this
before writing a single line of voice-over.

**Summary:** {len(supported)} supported · {len(weakened)} weakened · {len(rejected)} REJECTED

**What the script says in fixed words:** {"all of it still holds." if not missing else "no script was written, because the data doesn't show: " + "; ".join(missing) + "."}

---

## Claims that did NOT survive

{"".join(block(c) for c in rejected) if rejected else "_None._"}

---

## Claims that survived but need qualifying language

{"".join(block(c) for c in weakened) if weakened else "_None._"}

---

## Claims that held up

{"".join(block(c) for c in supported) if supported else "_None._"}

---

## Standing rules for this script

1. A REJECTED claim may still appear — but only as an example of a hypothesis the
   data refuted. Never as evidence.
2. A WEAKENED claim must carry its qualifier in the same sentence, not in a
   caption or a pinned comment.
3. Sample sizes go on screen wherever an average is quoted.
4. Any period before September 2026 must be described as reconstructed.
"""
