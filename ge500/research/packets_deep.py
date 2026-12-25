"""Charts and briefs for the three commissioned deep-dive packets."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from ge500.research import charts as C
from ge500.research import due_diligence as DD
from ge500.research import event_study as ES
from ge500.research import events as EV
from ge500.research import metrics as M
from ge500.research.data import ResearchData
from ge500.research.finders_deep import STYLES
from ge500.research.model import Story
from ge500.research.packet import _numbered
from ge500.research.production import _ord

log = logging.getLogger(__name__)
plt = C.plt


def _pct(x, digits=1):
    return "n/a" if x is None else f"{x * 100:+.{digits}f}%"


# ================================================================== charts ====

def bond_charts(d: ResearchData, out: Path) -> list[C.ChartRecord]:
    bond = d.bond[d.bond.index >= d.start].dropna()
    cal = EV.load_calendar(verified_only=True)
    records = []

    fig, ax = plt.subplots(figsize=(11, 5.5))
    (bond / 1e6).plot(ax=ax, color=C.ACCENT, lw=1.8)
    for label, date, colour in [("GE tax", "2021-12-09", C.BLUE),
                                ("Bond $ price change", "2024-06-25", C.UP),
                                ("Membership price change", "2024-09-27", C.DOWN)]:
        ts = pd.Timestamp(date)
        if bond.index[0] <= ts <= bond.index[-1]:
            ax.axvline(ts, color=colour, lw=1.1, ls="--")
            ax.text(ts, ax.get_ylim()[1] * 0.97, f" {label}", color=colour,
                    fontsize=8, rotation=90, va="top")
    C._style(ax, "Old School Bond, gp price", "million gp")
    records.append(C.ChartRecord(
        C._save(fig, out, "bond_price.png"), "Bond gp price",
        "The gp price of one Old School Bond, with three verified real-money and "
        "economy events marked.",
        "The rise is not smooth: it is flat for years, then steps up through 2023-24.",
        "That the Bond's gp price responds to identifiable events, not drift alone.",
        "RECONSTRUCTED",
        "Marked dates are verified from the OSRS Wiki, but proximity is not proof of cause."))

    ge = d.series("GE500")
    real = M.deflate(ge, bond)
    fig, ax = plt.subplots(figsize=(11, 5.5))
    (ge / ge.iloc[0] * 100).plot(ax=ax, color=C.BLUE, lw=1.7, label="GE500 (gp)")
    (real * 100).plot(ax=ax, color=C.DOWN, lw=1.7, label="GE500 priced in Bonds")
    (bond / bond.iloc[0] * 100).plot(ax=ax, color=C.ACCENT, lw=1.4, ls="--", label="Bond (gp)")
    ax.axhline(100, color=C.DIM, lw=0.8, ls="--")
    C._style(ax, "The same index, measured in gp and measured in Bonds", "index (start = 100)")
    ax.legend(facecolor=C.BG, edgecolor=C.GRID, labelcolor=C.FG, fontsize=9)
    records.append(C.ChartRecord(
        C._save(fig, out, "bond_real_terms.png"), "Nominal vs Bond-denominated",
        "GE500 in gp, the Bond in gp, and GE500 divided by the Bond.",
        f"Over the same days GE500 moves {_pct(float(ge.asof(real.index[-1]) / ge.asof(real.index[0]) - 1))} in gp and "
        f"{_pct(float(real.iloc[-1] - 1))} in Bonds.",
        "That prices in gp and prices in Bonds tell different stories.",
        "RECONSTRUCTED",
        "The Bond is a gp-denominated benchmark, not an exchange rate."))

    yearly = M.calendar_year_returns(bond)
    yearly = yearly[yearly["return"].notna()]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    colours = [C.UP if v > 0 else C.DOWN for v in yearly["return"]]
    ax.bar(yearly["year"].astype(str), yearly["return"] * 100, color=colours)
    ax.axhline(0, color=C.DIM, lw=1)
    C._style(ax, "Bond gp price change by calendar year", "%")
    records.append(C.ChartRecord(
        C._save(fig, out, "bond_yearly.png"), "Bond by calendar year",
        "Year-on-year change in the Bond's gp price.",
        f"The largest rise is {int(yearly.loc[yearly['return'].idxmax(), 'year'])}, the largest fall or smallest rise "
        f"{int(yearly.loc[yearly['return'].idxmin(), 'year'])}.",
        "How the change is spread over the years.",
        "RECONSTRUCTED", "Partial years are included; figures.csv marks them (calendar_years)."))

    fig, ax = plt.subplots(figsize=(11, 5))
    for label, date, colour in [("GE Tax 2021-12-09", "2021-12-09", C.BLUE),
                                ("Bond $ change 2024-06-25", "2024-06-25", C.UP),
                                ("Membership change 2024-09-27", "2024-09-27", C.DOWN)]:
        ts = pd.Timestamp(date)
        window = bond.loc[ts - pd.Timedelta(days=30):ts + pd.Timedelta(days=60)]
        if len(window) < 10:
            continue
        base = float(bond.asof(ts - pd.Timedelta(days=1)))
        rel = (window / base - 1) * 100
        rel.index = (rel.index - ts).days
        rel.plot(ax=ax, lw=1.7, color=colour, label=label)
    ax.axvline(0, color=C.DIM, lw=1, ls="--")
    ax.axhline(0, color=C.DIM, lw=0.8)
    C._style(ax, "Bond price around three verified events (day 0 = event)", "% vs day -1")
    ax.legend(facecolor=C.BG, edgecolor=C.GRID, labelcolor=C.FG, fontsize=9)
    records.append(C.ChartRecord(
        C._save(fig, out, "bond_events.png"), "Event windows",
        "Bond price in the 30 days before and 60 days after three verified events.",
        "How each line moves after day 0, and that it was often already moving before.",
        "The direction and speed of the move around each date, not its cause.",
        "RECONSTRUCTED",
        "Other updates landed in the same weeks — see the confounder table."))
    return records


def style_charts(d: ResearchData, out: Path) -> list[C.ChartRecord]:
    records = []
    colours = {"Melee Equipment": C.DOWN, "Ranged Equipment": C.UP,
               "Magic Equipment": C.BLUE}

    fig, ax = plt.subplots(figsize=(11, 5.5))
    for style in STYLES:
        s = d.series(style)
        (s / s.iloc[0] * 100).plot(ax=ax, lw=1.8, color=colours[style], label=style)
    ax.axhline(100, color=C.DIM, lw=0.8, ls="--")
    C._style(ax, "The three combat style gear indices, rebased to 100", "index")
    ax.legend(facecolor=C.BG, edgecolor=C.GRID, labelcolor=C.FG, fontsize=9)
    rebased = pd.DataFrame({s: d.series(s) / d.series(s).iloc[0] for s in STYLES}).dropna()
    below = float((rebased.idxmin(axis=1) == STYLES[0]).mean())
    records.append(C.ChartRecord(
        C._save(fig, out, "styles_longrun.png"), "Three styles since inception",
        "Melee, Ranged and Magic equipment indices on a common base.",
        f"Melee is the lowest of the three on {below * 100:.0f}% of the days.",
        "How differently the market has priced the styles.",
        "RECONSTRUCTED / OBSERVED",
        "Accessories (jewellery, capes, boots, gloves, shields) are a separate sector."))

    ew = d.series("GE500 Equal Weight")
    ew.name = "GE500EW"
    cal = EV.load_calendar(verified_only=True)
    gear = cal[cal["category"].isin(["boss", "combat", "region", "raid"])]
    rows = []
    for r in gear.itertuples():
        entry = {"event": r.title, "date": r.date}
        for style in STYLES:
            s = d.series(style)
            s.name = style
            res = ES.study(s, r.date, r.title, benchmark=ew)
            entry[style] = (res.abnormal.get("7d") if res else None)
        rows.append(entry)
    table = pd.DataFrame(rows, columns=["event", "date", *STYLES]).dropna(subset=STYLES, how="all")
    if not table.empty:
        fig, ax = plt.subplots(figsize=(11, 5.5))
        x = np.arange(len(table))
        width = 0.26
        for i, style in enumerate(STYLES):
            ax.bar(x + (i - 1) * width, table[style].fillna(0) * 100, width,
                   color=colours[style], label=style)
        ax.set_xticks(x)
        ax.set_xticklabels([f"{t[:22]}\n{dte.date()}" for t, dte
                            in zip(table["event"], table["date"])],
                           fontsize=7, rotation=30, ha="right")
        ax.axhline(0, color=C.DIM, lw=1)
        C._style(ax, "7-day abnormal return by style around gear releases",
                 "percentage points vs equal weight")
        ax.legend(facecolor=C.BG, edgecolor=C.GRID, labelcolor=C.FG, fontsize=9)
        records.append(C.ChartRecord(
            C._save(fig, out, "styles_events.png"), "Style reaction to releases",
            "Each style's 7-day return minus the equal-weight index, around verified "
            "boss and combat releases.",
            "Whether the three bars of a release point the same way.",
            "How evenly or unevenly a release moves the styles.",
            "RECONSTRUCTED",
            "Small sample; several events have other updates in the same week."))

    rows = []
    for style in STYLES:
        yearly = M.calendar_year_returns(d.series(style))
        for rec in yearly.to_dict("records"):
            if rec["return"] is not None:
                rows.append({"style": style, "year": rec["year"], "return": rec["return"]})
    yr = pd.DataFrame(rows).pivot(index="year", columns="style", values="return")
    fig, ax = plt.subplots(figsize=(10, 5))
    yr[STYLES].plot.bar(ax=ax, color=[colours[s] for s in STYLES], width=0.8)
    ax.axhline(0, color=C.DIM, lw=1)
    C._style(ax, "Combat style returns by calendar year", "return")
    ax.legend(facecolor=C.BG, edgecolor=C.GRID, labelcolor=C.FG, fontsize=9)
    records.append(C.ChartRecord(
        C._save(fig, out, "styles_yearly.png"), "Style returns by year",
        "Each style's calendar-year return.",
        f"Melee leads in {int((yr[STYLES].idxmax(axis=1) == STYLES[0]).sum())} of {len(yr)} years.",
        "Whether the ranking is stable from year to year.",
        "RECONSTRUCTED", "Partial years are included; figures.csv marks them (calendar_years)."))
    return records


def _always_negative(by_cat: pd.DataFrame) -> str:
    cats = by_cat[by_cat["share_negative"] == 1.0]["category"].tolist() if len(by_cat) else []
    return f"Negative in every instance: {', '.join(cats)}." if cats else "No type of update is negative in every instance."


def _nex_text(week: dict) -> str:
    return ", ".join(f"{name.split()[0].lower()} {_pct(v['return_7d'])}" for name, v in week.items())


def shock_charts(d: ResearchData, out: Path) -> list[C.ChartRecord]:
    ge = d.series("GE500")
    ge.name = "GE500"
    ew = d.series("GE500 Equal Weight")
    ew.name = "GE500EW"
    cal = EV.load_calendar(verified_only=True)
    records = []

    fig, ax = plt.subplots(figsize=(12, 5.5))
    ge.plot(ax=ax, color=C.BLUE, lw=1.4)
    weekly = (ge / ge.shift(7) - 1).dropna()
    picked = []
    for date in weekly.abs().sort_values(ascending=False).index:
        if any(abs((date - p).days) < 21 for p in picked):
            continue
        picked.append(date)
        ax.axvspan(date - pd.Timedelta(days=7), date,
                   color=C.DOWN if weekly.loc[date] < 0 else C.UP, alpha=0.22)
        if len(picked) == 8:
            break
    C._style(ax, "GE500 with the eight largest weekly moves shaded", "index level")
    records.append(C.ChartRecord(
        C._save(fig, out, "shocks_timeline.png"), "Shock timeline",
        "The index with its eight largest weekly windows highlighted.",
        "By the year they ended in: " + ", ".join(
            f"{y} {n}" for y, n in pd.Series([p.year for p in picked]).value_counts().sort_index().items()) + ".",
        "Whether the largest moves cluster in time.",
        "RECONSTRUCTED", "De-clustered so one event cannot occupy several slots."))

    by_cat = ES.aggregate_by_category(ES.study_many(d.gear(), cal, benchmark=ew), "7d")
    if not by_cat.empty:
        fig, ax = plt.subplots(figsize=(10, 5))
        colours = [C.DOWN if v < 0 else C.UP for v in by_cat["mean_reaction"]]
        ax.barh(by_cat["category"], by_cat["mean_reaction"] * 100, color=colours)
        for i, (_, r) in enumerate(by_cat.iterrows()):
            ax.text(0, i, f"  n={int(r['events'])}", color=C.DIM, fontsize=8, va="center")
        ax.axvline(0, color=C.DIM, lw=1)
        C._style(ax, "Mean 7-day return of gear by update category",
                 "percentage points vs equal weight")
        records.append(C.ChartRecord(
            C._save(fig, out, "shocks_category.png"), "Reaction by update type",
            "Average 7-day return of the equipment sector indices minus GE500 Equal Weight, by type of update.",
            _always_negative(by_cat),
            "How gear moved around each type of update.",
            "RECONSTRUCTED",
            "Sample sizes are small and printed on each bar; economy events include "
            "the GE tax, which is a different mechanism entirely."))

    nex = pd.Timestamp("2022-01-05")
    fig, ax = plt.subplots(figsize=(11, 5.5))
    for name, colour in [("GE500", C.BLUE), ("Melee Equipment", C.DOWN),
                         ("Ranged Equipment", C.UP), ("Magic Equipment", C.ACCENT)]:
        if name not in d.values.columns:
            continue
        s = d.series(name)
        window = s.loc[nex - pd.Timedelta(days=30):nex + pd.Timedelta(days=60)]
        if len(window) < 10:
            continue
        base = float(s.asof(nex - pd.Timedelta(days=1)))
        rel = (window / base - 1) * 100
        rel.index = (rel.index - nex).days
        rel.plot(ax=ax, lw=1.7, color=colour, label=name)
    ax.axvline(0, color=C.DIM, lw=1.2, ls="--")
    ax.axhline(0, color=C.DIM, lw=0.8)
    C._style(ax, "Nex release, 5 January 2022 (day 0)", "% vs day -1")
    ax.legend(facecolor=C.BG, edgecolor=C.GRID, labelcolor=C.FG, fontsize=9)
    records.append(C.ChartRecord(
        C._save(fig, out, "shock_nex.png"), "The Nex window",
        "GE500 and the three style indices for 30 days before and 60 days after Nex.",
        f"The week of the release: {_nex_text(ES.week_of(d, ES.NEX, STYLES))}. Nex dropped a ranged "
        "best-in-slot weapon.",
        "Whether the styles reacted differently.",
        "RECONSTRUCTED",
        "Nex Changes & Tweaks followed on 12 January, inside the same window."))
    return records


# ================================================================== briefs ====

def bond_brief(d: ResearchData, story: Story, numbers: pd.DataFrame,
               records: list[C.ChartRecord], timeline: pd.DataFrame) -> str:
    e = story.evidence
    bond = d.bond[d.bond.index >= d.start].dropna()
    reactions = e.get("event_reactions", {})
    mech = e["mechanics_verified"]
    yearly = pd.DataFrame(e["calendar_years"])
    year_rows = "\n".join(
        f"| {int(r['year'])} | {r['start']:,.0f} | {r['end']:,.0f} | {r['return'] * 100:+.1f}% |"
        for r in yearly.to_dict("records") if r["return"] is not None)
    deflated = e["indices_deflated_by_bond"]
    worst_real = sorted(deflated.items(), key=lambda kv: kv[1])[:5]
    best_real = sorted(deflated.items(), key=lambda kv: kv[1], reverse=True)[:5]

    def reaction_row(label):
        r = reactions.get(label)
        if not r:
            return f"| {label} | — | — | — | — |"
        conf = "; ".join(f"{c['title']} ({c['days_from_market_date']:+d}d)"
                         for c in r["confounders_within_10d"]) or "none within 10 days"
        return (f"| {label} ({r['date']}) | {r['return_7d'] * 100:+.2f}% | "
                f"{r['return_30d'] * 100:+.2f}% | {r['z_30d']:+.2f} / "
                f"{_ord(max(1, round(r['percentile_30d'])))} | {conf} |")

    chart_block = "\n".join(
        f"### `{r.filename}` — {r.title}\n\n- **Shows:** {r.shows}\n"
        f"- **Notice:** {r.notice}\n- **Supports:** {r.supports}\n"
        f"- **Provenance:** {r.provenance}\n- **Caveat:** {r.caveat}\n" for r in records)

    tax, money = DD.check_bond_tax_seasonality(d), DD.check_bond_realmoney_events(d)
    years = (bond.index[-1] - bond.index[0]).days // 365
    nothing_kept_up, up = not e["indices_that_beat_the_bond"], e["total_return"] > 0
    move, year_before = tax.numbers.get("tax_year_move"), tax.numbers["per_year_dec09_to_jan08"].get(2020)
    hooks = _numbered([
        (f"\"In {bond.index[0].year} a Bond cost {e['start_gp']:,.0f} gp. In {bond.index[-1]:%B %Y} it cost "
         f"{e['end_gp']:,.0f}.\"", True),
        ("\"This is the only item in RuneScape whose supply is bought with real money.\"", True),
        ("\"Every index I track lost value against the Bond. Every single one.\"", nothing_kept_up),
        (f"\"In December 2021 Jagex taxed the Grand Exchange, and the Bond fell {abs(move or 0) * 100:.0f}% in a month. "
         f"A year earlier, without a tax, it had fallen {abs(year_before or 0) * 100:.0f}% over the same days.\"",
         move is not None and year_before is not None and year_before < move < 0),
        ("\"Your bank has not grown. It has shrunk, and I can show you by exactly how much.\"", nothing_kept_up)])
    titles = _numbered([
        (f"The Old School Bond, Explained With {years} Years Of Data", True),
        ("What The Bond Says About RuneScape's Economy", True),
        ("Your GP Is Worth Less Than You Think", up),
        (f"The Bond Went Up {_pct(e['total_return'], 0)}. Nothing Else Kept Up.", up and nothing_kept_up),
        ("RuneScape's Only Real-Money Item, Analysed", True),
        ("Did The Grand Exchange Tax Move The Bond? I Checked.", True),
        (f"{years} Years Of Bond Prices In Twelve Minutes", True),
        ("What Happens To The Bond When Jagex Raises Prices?", True)])

    return f"""# Research brief — A financial analysis of the Old School Bond

**Score** {story.score.total}/100 · **Confidence** {story.confidence} ·
**Provenance** {story.provenance} · **Causal claim:** {story.causal_claim}

**Window:** {story.window[0]} to {story.window[1]} · {story.window_rationale}

Every number is computed from the GE500 database or quoted from a cited wiki page.
Nothing here is model-generated.

---

## Working title

> **"The Old School Bond: {_pct(e['total_return'], 0)} in {(bond.index[-1] - bond.index[0]).days // 365} Years"**

---

## Core finding

The Bond went from **{e['start_gp']:,.0f} gp** to **{e['end_gp']:,.0f} gp**
({_pct(e['total_return'])}, {_pct(e['annualised_return'])} a year). Its record high was
**{e['record_high_gp']:,.0f} gp on {e['record_high_date']}**; its low was
{e['record_low_gp']:,.0f} gp on {e['record_low_date']}.

Priced in Bonds rather than gp, **{len(deflated) - len(e['indices_that_beat_the_bond'])}
of {len(deflated)} published indices lost value**. A gp held since {bond.index[0].year}
buys **{1 + e['gp_value_vs_bond']:.0%}** as much Bond as it did.

---

## How the Bond actually works (verified, OSRS Wiki)

This section matters because most viewers half-know it and the mechanics drive the price.

| Property | Fact |
| --- | --- |
| How it enters the game | {mech['entry']} |
| After being traded | Becomes untradeable |
| Making it tradeable again | Costs {mech['retradeable_fee']} |
| Redemption | {mech['redemption']} |
| Grand Exchange buy limit | {mech['ge_buy_limit']} |
| Grand Exchange tax | **Exempt** — the wiki states this is because a fee is already charged converting an untradeable bond back to tradeable |

Two consequences worth stating on camera:

1. **Supply is bought with real money.** Every tradeable Bond on the Grand Exchange
   was created by somebody paying Jagex. That makes the Bond the only item whose
   supply curve sits partly outside the game.
2. **Demand is gp-funded membership.** The buyer is paying gp to avoid paying cash.
   So the gp price is roughly "how much gp the marginal player will pay for a
   fortnight of membership".

---

## Three events that could have moved it

| Event | 7-day | 30-day | z / percentile (30d) | Other updates within 10 days |
| --- | --- | --- | --- | --- |
{reaction_row("Grand Exchange Tax & Item Sink")}
{reaction_row("Bond real-money price change")}
{reaction_row("Membership & Bonds price change")}

**Read these carefully.**

- **GE Tax & Item Sink (9 Dec 2021).** The idea: a 1% sales tax and an item sink take gp
  out of the game, so each gp buys more and the Bond costs fewer of them.
  **Check: {tax.verdict}.** {tax.finding} {tax.consequence}
- **The two real-money price changes. Check: {money.verdict}.** {money.finding}
  {money.consequence}

---

## Real-world money, and the part we cannot measure

This is the section to get right, because it is where a video like this usually
goes wrong.

**What is verifiable.** A Bond is bought from Jagex for real currency. The wiki
records the 25 June 2024 price change (about USD 8.99 / GBP 5.99 / EUR 7.99 per
bond) and a separate membership price change on 27 September 2024. Those are
Jagex's list prices, published by Jagex.

**What follows economically.** If the cash price of a Bond rises, each Bond that
enters the game costs its buyer more, so fewer are supplied at any given gp price.
Standard supply reasoning says the gp price should rise. What the data shows after both
2024 events is in the table and the check above.

**The black market.** Real-world trading — buying gp for cash outside the game —
exists, and it is against the game's rules; accounts involved are banned. It is
relevant here for one reason only: it is a **substitute** for the Bond. A player who
wants gp for cash can either buy a Bond and sell it on the Grand Exchange, or break
the rules. Economically, the illegal market puts a ceiling on what the legitimate
route can charge, and enforcement action against it should push demand toward Bonds.

**What we cannot do.** We have no data on black-market prices or volumes, and we
are not going to source any. This project measures the Grand Exchange. Any claim
about the size of that market, its price, or its direction would be invention, so
the video should say plainly: *this is a real force acting on the Bond, and it is
one we cannot observe.* That is a more honest and more interesting statement than a
fabricated number.

**Do not** name sites, quote gold prices, or explain how any of it works. The
analytical point stands without it.

---

## Bond by calendar year

| Year | Start gp | End gp | Change |
| --- | --- | --- | --- |
{year_rows}

Worst drawdown: **{_pct(e['max_drawdown'])}** from the {e['drawdown_peak']} peak to
{e['drawdown_trough']}.

---

## What kept up with the Bond, and what did not

{"Nothing did. Measured in Bonds, every published index is negative." if nothing_kept_up else f"Ahead of the Bond: {', '.join(e['indices_that_beat_the_bond'])}."}

**Furthest behind:** {", ".join(f"{k} {_pct(v)}" for k, v in worst_real)}

**Closest to keeping pace:** {", ".join(f"{k} {_pct(v)}" for k, v in best_real)}

{"That not one of them kept up is the single strongest line in this video." if nothing_kept_up else ""}

---

## Suggested structure (10–12 minutes)

| Time | Beat |
| --- | --- |
| 0:00 | Hook: the Bond's gp price then and now. |
| 0:45 | What a Bond is, mechanically, from the wiki table above. |
| 2:00 | The price chart; note whether it is a smooth trend. |
| 3:15 | Year by year: where the rise actually happened. |
| 4:30 | Event one — the GE tax: what one would expect, and what the check above found. |
| 6:00 | Events two and three — the 2024 real-money price changes. |
| 7:30 | Priced in Bonds: what actually happened to the goods market. |
| 9:00 | Real money, membership pricing, and the black market we cannot measure. |
| 10:30 | Limitations, then close. |

---

## Hook options

{hooks}

---

## Title options

{titles}

---

## Thumbnail concepts

1. Bond-shaped graphic centred, gp figure then vs now either side, big arrow up.
2. A line chart with the three event dates marked and the word "WHY?".
3. Split panel: "{e['start_gp'] / 1e6:.1f}M" and "{e['end_gp'] / 1e6:.1f}M".
4. A downward bar labelled "everything else, priced in Bonds".
5. Original artwork of a scale weighing coins against a membership card.

---

## Charts

{chart_block}

---

## Counterarguments — read before scripting

1. **The Bond is not an exchange rate.** Its cash price is set by Jagex, not a market;
   redemption is one-way; it cannot be sold back for cash. "gp/USD" is wrong.
2. **Two demand sources are mixed.** The gp price reflects demand for membership *and*
   gp supply. A rising Bond does not by itself prove inflation.
3. **Supply is administered.** Jagex chooses the cash price and can change it, as it
   did in June 2024. Some of the move is a pricing decision, not market discovery.
4. **The month after the GE tax has confounders.** It is also the month around Christmas,
   which has its own pattern in other years; see the check above.
5. **Reconstructed history.** Everything before September 2026 comes from guide-price
   history for items still tradeable today.
6. **Bonds are GE-tax exempt**, so any story linking the tax to the Bond must run
   through gp scarcity, not through the Bond being taxed.
"""


def style_brief(d: ResearchData, story: Story, numbers: pd.DataFrame,
                records: list[C.ChartRecord], timeline: pd.DataFrame) -> str:
    e = story.evidence
    ps = e["per_style"]
    mean_abn = e["mean_abnormal_7d_around_gear_releases"]
    reactions = pd.DataFrame(e["event_reactions"])

    style_rows = "\n".join(
        f"| {s} | {_pct(ps[s]['total_return'])} | {_pct(ps[s]['annualised'])} | "
        f"{ps[s]['peak']:.0f} ({ps[s]['peak_date']}) | {_pct(ps[s]['from_peak'])} | "
        f"{_pct(ps[s]['max_drawdown'])} | {ps[s]['vs_equal_weight_pp']:+.1f} pp |"
        for s in STYLES)

    event_rows = []
    for r in reactions.to_dict("records"):
        cells = []
        for s in STYLES:
            v = r.get(f"{s}_abn7")
            cells.append("—" if v is None or (isinstance(v, float) and np.isnan(v))
                         else f"{v * 100:+.2f}")
        event_rows.append(f"| {r['event']} | {r['date']} | " + " | ".join(cells) + " |")
    event_block = "\n".join(event_rows)

    chart_block = "\n".join(
        f"### `{r.filename}` — {r.title}\n\n- **Shows:** {r.shows}\n"
        f"- **Notice:** {r.notice}\n- **Supports:** {r.supports}\n"
        f"- **Provenance:** {r.provenance}\n- **Caveat:** {r.caveat}\n" for r in records)

    worst = min(STYLES, key=lambda s: ps[s]["total_return"])
    best = max(STYLES, key=lambda s: ps[s]["total_return"])

    nex = e["nex_week"]
    nex_abn = ", ".join(f"{k.split()[0].lower()} {_pct(v['abnormal_7d'])}" for k, v in nex.items())
    boss = DD.check_boss_effect(d)
    years, melee_worst = (d.end - d.start).days // 365, worst == "Melee Equipment"
    melee_nex = nex.get("Melee Equipment", {}).get("return_7d", 0.0)
    split = bool(nex) and melee_nex < -0.05 < nex.get("Ranged Equipment", {}).get("return_7d", -1.0)
    hooks = _numbered([
        (f"\"Three combat styles. Same {years} years. {e['spread_pp']:.0f} points of difference.\"", True),
        (f"\"When Nex released, melee gear fell {abs(melee_nex) * 100:.1f}% in a week. Ranged barely moved.\"", split),
        (f"\"Players argue about which style the game favours. The Grand Exchange has been voting on it every day since "
         f"{d.start.year}.\"", True),
        ("\"Melee gear is the worst-performing of the three. But not for the reason you think.\"", melee_worst),
        (f"\"I tracked the gear prices of every combat style in OSRS for {years} years.\"", True)])
    titles = _numbered([
        (f"Melee vs Ranged vs Magic — {years} Years Of Prices", True),
        ("Which Combat Style Has Lost The Most Value?", ps[worst]["total_return"] < 0),
        ("What Nex Did To Melee Gear", split),
        ("The Market Has An Opinion About Melee", melee_worst),
        ("The Combat Triangle, Priced", True),
        ("Why Ranged Gear Held Its Value And Melee Didn't",
         ps["Ranged Equipment"]["total_return"] >= 0 > ps["Melee Equipment"]["total_return"]),
        (f"I Tracked OSRS Gear Prices By Style Since {d.start.year}", True)])

    return f"""# Research brief — A financial analysis of the three combat styles

**Score** {story.score.total}/100 · **Confidence** {story.confidence} ·
**Provenance** {story.provenance} · **Causal claim:** {story.causal_claim}

**Window:** {story.window[0]} to {story.window[1]} · {story.window_rationale}

---

## Working title

> **"Melee, Ranged, Magic: {years} Years Of Gear Prices"**

---

## Core finding

The three combat styles have not been priced alike. **{best}** returned
{_pct(ps[best]['total_return'])} since {story.window[0]} while **{worst}** returned
{_pct(ps[worst]['total_return'])} — a spread of **{e['spread_pp']:.1f} percentage points**.

| Style | Total | Annualised | Peak | From peak | Max drawdown | vs equal weight |
| --- | --- | --- | --- | --- | --- | --- |
{style_rows}

The premise worth testing on camera — that melee is the least useful style at high-level
PvM and that this shows up in prices — is **{"partially supported" if melee_worst else "not supported"}**: the
weakest of the three by total return is {worst}. Its index moved {_pct(ps[worst]['total_return'])}, and the gap
between the styles is {e['spread_pp']:.0f} points over {years} years.

---

## The strongest evidence: how each style reacts to a gear release

Seven-day abnormal return (style return minus the equal-weight index) around every
verified boss, combat, raid and region release in the calendar.

| Release | Date | Melee | Ranged | Magic |
| --- | --- | --- | --- | --- |
{event_block}

Mean 7-day abnormal reaction across these releases:
{", ".join(f"**{k}** {v * 100:+.2f} pp" for k, v in mean_abn.items())}

**The Nex case (5 January 2022).** Nex introduced a ranged best-in-slot weapon. In that
week the styles moved: {_nex_text(nex) or "not measured"}. Against the typical item: {nex_abn or "not measured"}.
A supply shock to one style would show as that style moving differently from the others.

---

## Facts, correlations, hypotheses

**Facts.** The three style indices returned {", ".join(f"{s.split()[0]} {_pct(ps[s]['total_return'])}" for s in STYLES)}.
{worst} is the weakest.

**Correlations.** Boss releases and gear — {boss.verdict}: {boss.finding} {boss.consequence}

**Hypotheses (not established).**
- *Power creep.* Each new best-in-slot item may reduce demand for the previous one.
  *Evidence needed:* item-level paths for direct replacements against a control group.
- *Style relevance.* If melee is less useful at high-level PvM, its gear should carry a
  lower premium. *Evidence needed:* an independent measure of style usage — kill counts
  or drop-log data — which we do not have. **Do not assert this from prices alone;
  prices are consistent with it, not proof of it.**
- *Supply concentration.* Melee's index may contain more items whose supply grew faster.
  *Evidence needed:* per-item supply proxies.

---

## Suggested structure (9–11 minutes)

| Time | Beat |
| --- | --- |
| 0:00 | Hook: three styles, three charts. |
| 1:00 | What the style indices contain (and that accessories are separate). |
| 2:00 | The headline table. |
| 3:30 | Year by year — is the ranking stable? |
| 5:00 | The Nex experiment, in detail. |
| 7:00 | The general pattern across all gear releases. |
| 8:30 | Does this prove melee is worse? No — and here is what would. |
| 10:00 | Close. |

---

## Hook options

{hooks}

---

## Title options

{titles}

---

## Thumbnail concepts

1. Three lines diverging, labelled with original sword/bow/staff silhouettes.
2. "MELEE {_pct(ps['Melee Equipment']['total_return'], 0)}" in large type against the other two.
3. The Nex event chart with the ranged line circled.
4. A triangle graphic with one corner visibly lower.
5. Split thumbnail: "{_pct(melee_nex)} IN A WEEK" over a date stamp.

---

## Charts

{chart_block}

---

## Counterarguments

1. **Prices are not usefulness.** A cheap item can be excellent; supply drives price too.
   The video must not equate a falling index with a weak combat style.
2. **Sector definition.** Style indices hold weapons and body armour only. Jewellery,
   boots, capes, gloves and shields sit in Accessories, and moving them would change the
   numbers.
3. **Small event sample.** The release table has a handful of events. One more release
   could move the averages materially.
4. **Confounders.** Several releases have other updates in the same week; the timeline
   lists them.
5. **Cap effects.** Each sector index applies the tightest cap feasible for its own
   universe size, so the three are not weighted identically.
6. **Survivorship.** Items released after the window's start are absent from long-run
   item comparisons.
"""


def shocks_brief(d: ResearchData, story: Story, numbers: pd.DataFrame,
                 records: list[C.ChartRecord], timeline: pd.DataFrame) -> str:
    e = story.evidence
    shocks = e["shocks"]
    by_cat = pd.DataFrame(e["reaction_by_category_7d"])

    shock_rows = []
    for s in shocks:
        updates = "; ".join(f"{u['title']} ({u['days_from_market_date']:+d}d)"
                            for u in s["candidate_updates"]) or "**no update within 7 days**"
        z = "—" if s["z_7d"] is None else f"{s['z_7d']:+.2f}"
        shock_rows.append(
            f"| {s['window_start']} → {s['window_end']} | {s['return_7d'] * 100:+.2f}% | "
            f"{z} | {s['index_before']:.1f} → {s['index_after']:.1f} | {updates} |")
    shock_block = "\n".join(shock_rows)

    cat_rows = "\n".join(
        f"| {r['category']} | {int(r['events'])} | {r['mean_reaction'] * 100:+.2f}% | "
        f"{r['median_reaction'] * 100:+.2f}% | {r['share_negative'] * 100:.0f}% |"
        for r in by_cat.to_dict("records"))

    chart_block = "\n".join(
        f"### `{r.filename}` — {r.title}\n\n- **Shows:** {r.shows}\n"
        f"- **Notice:** {r.notice}\n- **Supports:** {r.supports}\n"
        f"- **Provenance:** {r.provenance}\n- **Caveat:** {r.caveat}\n" for r in records)

    worst = shocks[0]
    boss = DD.check_boss_effect(d)
    years = (d.end - d.start).days // 365
    fell = worst["return_7d"] < 0
    nex_worst = ES.worst_week_began_after_nex(d.series("GE500"))
    rebuilt = sum(d.tier_for("GE500", pd.Timestamp(s["window_start"]), pd.Timestamp(s["window_end"])) != "OBSERVED"
                  for s in shocks)
    quiet = e["calendar_verified"] > 0 and sum(not s["candidate_updates"] for s in shocks) >= 2
    hooks = _numbered([
        ("\"This is the worst week the Grand Exchange has ever had. It started the day after Jagex released a boss.\"",
         nex_worst),
        (f"\"I ranked every week in {years} years of Grand Exchange data. Here are the {len(shocks)} largest.\"", True),
        ("\"Some of RuneScape's biggest market moves have no update anywhere near them.\"", quiet),
        (f"\"A {abs(worst['return_7d']) * 100:.0f}% move in a week. In an index of five hundred items.\"", True),
        ("\"Every time Jagex releases a boss, the same thing happens to gear prices.\"",
         boss.verdict == DD.SUPPORTED and boss.numbers["all_negative"])])
    titles = _numbered([
        ("The Biggest Weeks In Grand Exchange History", True),
        ("What Nex Did To The Grand Exchange", nex_worst),
        ("Do New Bosses Actually Crash Gear Prices?", bool(boss.numbers)),
        (f"{years} Years Of OSRS Market Shocks", True),
        (f"The Week The Grand Exchange Fell {abs(worst['return_7d']) * 100:.0f}%", fell),
        ("I Matched Every Big Market Move To Jagex's Update Calendar", e["calendar_verified"] > 0)])

    return f"""# Research brief — The biggest days in Grand Exchange history

**Score** {story.score.total}/100 · **Confidence** {story.confidence} ·
**Provenance** {story.provenance} · **Causal claim:** {story.causal_claim}

**Window:** {story.window[0]} to {story.window[1]} · {story.window_rationale}

---

## Working title

> **"The Biggest Weeks In Grand Exchange History"**

---

## Core finding

The largest weekly move in the record is **{worst['return_7d'] * 100:+.2f}%** over
{worst['window_start']} to {worst['window_end']}, taking GE500 from
{worst['index_before']:.1f} to {worst['index_after']:.1f}. Its z-score of
{worst['z_7d']:+.2f} means it is roughly {abs(worst['z_7d']):.1f} standard deviations
from a normal week for this index, the largest move measured.

{"That week began with **Nex: The Fifth General**, released 5 January 2022 (OSRS Wiki). Nex introduced a new tier of high-end equipment." if nex_worst else ""}

---

## The eight biggest weeks

Windows are de-clustered by 21 days so one episode cannot occupy several rows.
The final column lists **every** verified update within 7 days — including ones that
complicate the story.

| Window | Move | z | Index | Verified updates within 7 days |
| --- | --- | --- | --- | --- |
{shock_block}

---

## The general pattern: what kind of update moves the market?

Seven-day return of gear (the mean of the equipment sector indices) minus GE500 Equal
Weight, by update type, across {e['calendar_events']} verified calendar entries.

| Update type | Events | Mean | Median | Share negative |
| --- | --- | --- | --- | --- |
{cat_rows}

**"New bosses reprice gear downward" — {boss.verdict}.** {boss.finding} {boss.consequence}

{_always_negative(by_cat) + f" The most positive type is {by_cat.iloc[-1]['category']} ({by_cat.iloc[-1]['mean_reaction'] * 100:+.2f}%, {int(by_cat.iloc[-1]['events'])} events)." if len(by_cat) else "No update calendar is loaded, so nothing can be said about types of update."}

---

## Facts, correlations, hypotheses

**Facts.** The dated windows, their magnitudes and their z-scores are measured.{" The update dates are verified against the OSRS Wiki." if e['calendar_verified'] else ""}

**Correlations.** {"The largest weekly decline began the day after Nex. " if nex_worst else ""}{sum(bool(s["candidate_updates"]) for s in shocks)} of the
{len(shocks)} largest windows have a verified update within 7 days.

**Hypotheses.** That new high-end drops increase supply of the best equipment and
reprice the previous tier downward. *Evidence needed:* item-level supply data, and
matched control items unaffected by the release. We have neither, so the claim stays a
hypothesis.

**Never say** "Nex crashed the market".{' Say "the largest weekly decline on record began the day after Nex released".' if nex_worst else ""}

---

## Suggested structure (10–12 minutes)

| Time | Beat |
| --- | --- |
| 0:00 | Hook: the single worst week, with the number. |
| 1:00 | How the index works and what a "big week" means statistically. |
| 2:15 | Counting down the eight biggest weeks. |
| 6:00 | The Nex week in detail, with the style breakdown. |
| 8:00 | The general pattern by update type. |
| 9:30 | The weeks with no update — what else moves a market. |
| 11:00 | What this cannot prove. Close. |

---

## Hook options

{hooks}

---

## Title options

{titles}

---

## Thumbnail concepts

1. A falling line with the date stamped large and a boss silhouette in shadow.
2. "{worst['return_7d'] * 100:+.1f}% IN ONE WEEK" over the chart.
3. A calendar page with a crash overlaid.
4. Countdown framing: "#1" over the Nex week.
5. Two panels: "UPDATE" and "MARKET", with an arrow.

---

## Charts

{chart_block}

---

## Counterarguments

1. **Confounders are everywhere.** Several updates often land in the same week. The table
   lists every one in the calendar rather than hiding them.
2. **Selection.** These windows were chosen *because* they are extreme, so their
   z-scores are extreme by construction. The category table is the unbiased test.
3. **Small samples.** Several categories have one or two events.
4. **The index is turnover-weighted**, so a shock in a few heavyweight items moves it
   more than a broad move in small ones. Check breadth for each window.
5. **Reconstructed data.** {rebuilt} of the {len(shocks)} windows are from before the collector started.
6. **Timing granularity.** The data is daily; an update landing mid-day is measured
   from that day's close.
"""


BRIEF_BUILDERS = {
    "bond-financial-analysis": bond_brief,
    "combat-style-analysis": style_brief,
    "market-shocks": shocks_brief,
}

CHART_BUILDERS = {
    "bond-financial-analysis": bond_charts,
    "combat-style-analysis": style_charts,
    "market-shocks": shock_charts,
}
