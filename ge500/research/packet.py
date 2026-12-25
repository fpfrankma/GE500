"""Build a complete research packet for one story.

The packet is written so a video maker who has never seen the database can work
from it directly: every number carries its definition, date range and
provenance, every chart carries what to notice, and the counterargument section
actively attacks the headline.

No language model is involved. Titles, hooks and structure come from templates
filled with computed values.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd

from ge500.config import PROJECT_ROOT
from ge500.research import charts as C
from ge500.research import events as E
from ge500.research import metrics as M
from ge500.research.data import EQUIPMENT_SECTORS, SUPPLY_SECTORS, ResearchData
from ge500.research.model import Story

log = logging.getLogger(__name__)
OUT_ROOT = PROJECT_ROOT / "output" / "research"


def _pct(x, digits=1):
    return "n/a" if x is None else f"{x * 100:+.{digits}f}%"


def _abs_pct(x, digits=0):
    return "n/a" if x is None else f"{abs(x) * 100:.{digits}f}%"


# --------------------------------------------------------------------------------
# key numbers table
# --------------------------------------------------------------------------------

def key_numbers(d: ResearchData, story: Story) -> pd.DataFrame:
    """Every headline statistic with its definition, window and provenance."""
    rows: list[dict] = []

    def add(label, value, definition, window, provenance, note=""):
        rows.append({"statistic": label, "value": value, "definition": definition,
                     "date_range": window, "provenance": provenance, "note": note})

    span = f"{d.start.date()} to {d.end.date()}"
    eq = M.basket_index(d.values, EQUIPMENT_SECTORS)
    sup = M.basket_index(d.values, SUPPLY_SECTORS)
    eq_t, sup_t = M.pct_change(eq), M.pct_change(sup)
    ge, ew = d.series("GE500"), d.series("GE500 Equal Weight")

    add("Supplies group total return", _pct(sup_t),
        "Unweighted mean of the 5 supply sector indices, each rebased to 1.0 at the "
        "first shared date; total change over the window.",
        span, "RECONSTRUCTED -> OBSERVED")
    add("Equipment group total return", _pct(eq_t),
        "Unweighted mean of the 4 equipment sector indices, same construction.",
        span, "RECONSTRUCTED -> OBSERVED")
    add("Gap between the groups", f"{(sup_t - eq_t) * 100:.1f} pp",
        "Supplies total return minus equipment total return.", span,
        "RECONSTRUCTED -> OBSERVED")
    add("GE500 total return", _pct(M.pct_change(ge)),
        "Published GE500 index level, first to last observation.", span,
        "RECONSTRUCTED -> OBSERVED")
    add("GE500 Equal Weight total return", _pct(M.pct_change(ew)),
        "Same 500 constituents, equal weights.", span, "RECONSTRUCTED -> OBSERVED")
    add("Headline vs typical gap",
        f"{(M.pct_change(ew) - M.pct_change(ge)) * 100:.1f} pp",
        "Equal-weight total return minus GE500 total return.", span,
        "RECONSTRUCTED -> OBSERVED")

    for name in d.sector_names():
        s = d.series(name)
        if len(s) < 400:
            continue
        add(f"{name} total return", _pct(M.pct_change(s)),
            f"Published {name} sector index, first to last observation.", span,
            d.tier_for(name, s.index[0], s.index[-1]))

    if not d.bond.empty:
        bond = d.bond[d.bond.index >= d.start].dropna()
        bt = M.pct_change(bond)
        add("Old School Bond price change", _pct(bt),
            "Bond gp price, first to last observation in the index window.",
            f"{bond.index[0].date()} to {bond.index[-1].date()}", "RECONSTRUCTED",
            "The Bond's real-currency price is set by Jagex; this is a gp-denominated "
            "benchmark, not an exchange rate.")
        add("gp value against the Bond", _pct(1 / (1 + bt) - 1),
            "Reciprocal of the Bond's gp price change: how much Bond one gp buys.",
            f"{bond.index[0].date()} to {bond.index[-1].date()}", "RECONSTRUCTED")
        real_ge = M.deflate(ge, bond)
        if not real_ge.empty:
            add("GE500 deflated by the Bond", _pct(float(real_ge.iloc[-1] - 1)),
                "GE500 divided by the Bond price, both rebased to 1.0 at the start.",
                f"{real_ge.index[0].date()} to {real_ge.index[-1].date()}", "RECONSTRUCTED")

    ge_dd, peak, trough = M.max_drawdown(ge)
    add("GE500 maximum drawdown", _pct(ge_dd),
        "Deepest peak-to-trough decline in the published index.",
        f"{peak.date()} to {trough.date()}", "RECONSTRUCTED")
    add("GE500 record high", f"{ge.max():.2f}",
        "Highest published GE500 level.", f"set {ge.idxmax().date()}", "RECONSTRUCTED")

    if not d.breadth.empty:
        latest = d.breadth.dropna(subset=["pct_up"]).iloc[-1]
        add("Share of constituents advancing (latest)",
            f"{latest['pct_up'] * 100:.0f}%",
            f"Share of the {int(latest['n_comparable'])} constituents with a comparable "
            "price on consecutive days that rose.",
            str(d.breadth.index[-1].date()),
            d.tier_for("GE500", d.breadth.index[-1], d.breadth.index[-1]))
    return pd.DataFrame(rows)


def figures(story: Story, checks=()) -> pd.DataFrame:
    """Every single figure behind a story and its checks, one per row, so that whatever a script or a chart quotes
    can be looked up."""
    rows: list[dict] = []

    def walk(source, path, value):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(source, f"{path}.{k}" if path else str(k), v)
        elif isinstance(value, (list, tuple)):
            for i, v in enumerate(value, start=1):
                walk(source, f"{path}.{i}" if path else str(i), v)
        else:
            rows.append({"source": source, "figure": path, "value": value})

    walk("story", "", story.evidence)
    for c in checks:
        walk(c.name, "", c.numbers)
    return pd.DataFrame(rows, columns=["source", "figure", "value"])


# --------------------------------------------------------------------------------
# packet assembly
# --------------------------------------------------------------------------------

def build(d: ResearchData, story: Story, out_root: Path = OUT_ROOT) -> Path:
    out = out_root / story.slug
    charts_dir = out / "charts"
    out.mkdir(parents=True, exist_ok=True)

    from ge500.research.packets_deep import BRIEF_BUILDERS, CHART_BUILDERS

    records: list[C.ChartRecord] = []
    if story.slug in CHART_BUILDERS:
        # deep-dive packets render their own chart set
        try:
            records = CHART_BUILDERS[story.slug](d, charts_dir)
        except Exception:
            log.exception("deep charts for %s failed", story.slug)
    else:
        for fn in (C.supplies_vs_equipment, C.sector_longrun, C.ge500_vs_equal_weight,
                   C.drawdown, C.real_vs_nominal, C.constituent_contributions,
                   C.breadth_vs_index):
            try:
                rec = fn(d, charts_dir)
                if rec:
                    records.append(rec)
            except Exception:
                log.exception("chart %s failed", fn.__name__)

    numbers = key_numbers(d, story)
    numbers.to_csv(out / "numbers.csv", index=False)
    figures(story).to_csv(out / "figures.csv", index=False)

    timeline = _timeline(d, story)
    timeline.to_csv(out / "timeline.csv", index=False)

    # _brief argues one story, supplies against equipment. Every other one that
    # has no brief of its own is told by its own finding and evidence.
    builder = BRIEF_BUILDERS.get(
        story.slug, _brief if story.slug == "supplies-vs-equipment" else _story_brief)
    (out / "research_brief.md").write_text(
        builder(d, story, numbers, records, timeline), encoding="utf-8")
    (out / "README.md").write_text(_readme(story, records), encoding="utf-8")
    (out / "sources.md").write_text(_sources(d), encoding="utf-8")
    (out / "story.json").write_text(json.dumps(story.as_dict(), indent=2, default=str),
                                    encoding="utf-8")
    log.info("packet written to %s", out)
    return out


def _timeline(d: ResearchData, story: Story) -> pd.DataFrame:
    """Dates where the data itself changed, plus candidate updates near them.

    The two are kept in separate columns and no causal link is asserted.
    """
    ge = d.series("GE500")
    eq = M.basket_index(d.values, EQUIPMENT_SECTORS)
    sup = M.basket_index(d.values, SUPPLY_SECTORS)
    rows = []

    def mark(date, what, detail):
        rows.append({"date": pd.Timestamp(date).date(), "market_event": what,
                     "detail": detail})

    mark(ge.index[0], "Index inception", f"GE500 published from {ge.index[0].date()} at 1000.00")
    mark(ge.idxmax(), "GE500 record high", f"{ge.max():.2f}")
    dd, peak, trough = M.max_drawdown(ge)
    mark(trough, "GE500 deepest trough", f"{dd * 100:.1f}% below the {peak.date()} peak")
    if not sup.empty:
        mark(sup.idxmax(), "Supplies group peak", f"{sup.max() * 100:.0f} (start = 100)")
    if not eq.empty:
        mark(eq.idxmax(), "Equipment group peak", f"{eq.max() * 100:.0f} (start = 100)")
    for name in d.sector_names():
        s = d.series(name)
        if len(s) < 400:
            continue
        mark(s.idxmax(), f"{name} peak", f"{s.max():.0f}")
    if not d.bond.empty:
        b = d.bond[d.bond.index >= d.start]
        mark(b.idxmax(), "Bond price record", f"{b.max():,.0f} gp")

    table = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    near = E.updates_near([pd.Timestamp(x) for x in table["date"]], window_days=45)
    if near.empty:
        table["candidate_updates_within_45d"] = "none loaded"
    else:
        joined = (near.groupby("market_date")
                      .apply(lambda g: "; ".join(
                          _update(r) for r in g.itertuples()), include_groups=False))
        table["candidate_updates_within_45d"] = table["date"].map(joined).fillna("none within 45 days")
    return table


def _update(r) -> str:
    """One update in the timeline, marked when its date wasn't checked or is only known to the month."""
    exact = str(r.date_precision).lower() == "day"
    when = f"{r.update_date}, {r.days_after_market_date:+d}d" if exact else f"{str(r.update_date)[:7]}, month precision"
    return f"{r.title} ({when}{'' if r.verified else ', unverified'})"


def _numbered(options: list[tuple[str, bool]]) -> str:
    """The options that the numbers of this packet support, numbered."""
    return "\n".join(f"{i}. {text}" for i, text in enumerate((t for t, ok in options if ok), start=1))


def _story_brief(d: ResearchData, story: Story, numbers: pd.DataFrame,
                 records: list[C.ChartRecord], timeline: pd.DataFrame) -> str:
    """A brief for any story: what it found, what that rests on, and nothing else."""
    evidence = "\n".join(f"| {k} | {v} |" for k, v in story.evidence.items()
                         if isinstance(v, (str, int, float, bool)))
    charts = "\n".join(f"- `{r.filename}`: {r.title}. {r.shows}" for r in records)
    return f"""# Research brief — {story.title_concept}

Generated by `python -m ge500 research packet`. Every number below is computed
from the GE500 database. Nothing here is model-generated.

**Story score:** {story.score.total}/100 · **Confidence:** {story.confidence} ·
**Provenance:** {story.provenance} · **Causal claim:** {story.causal_claim}

**Window:** {story.window[0]} to {story.window[1]}
**Why this window:** {story.window_rationale}

## The finding

{story.summary}

## What it rests on

| evidence | value |
|---|---|
{evidence}

## Background

The charts and `numbers.csv` describe the whole market over the full record, not
this story's window. Use them for context, not as evidence for the finding.

{charts}
"""


def _brief(d: ResearchData, story: Story, numbers: pd.DataFrame,
           records: list[C.ChartRecord], timeline: pd.DataFrame) -> str:
    """The YouTube research brief. Every figure is read from computed values;
    the prose around them is templated, never generated."""
    eq = M.basket_index(d.values, EQUIPMENT_SECTORS)
    sup = M.basket_index(d.values, SUPPLY_SECTORS)
    eq_t, sup_t = M.pct_change(eq), M.pct_change(sup)
    gap_pp = (sup_t - eq_t) * 100
    ge, ew = d.series("GE500"), d.series("GE500 Equal Weight")
    ge_t, ew_t = M.pct_change(ge), M.pct_change(ew)
    years = (d.end - d.start).days / 365.25

    sector_rows = []
    for name in d.sector_names():
        s = d.series(name)
        if len(s) < 400:
            continue
        sector_rows.append((name, M.pct_change(s)))
    sector_rows.sort(key=lambda r: r[1], reverse=True)
    best_name, best_val = sector_rows[0]
    worst_name, worst_val = sector_rows[-1]

    bond_line = ""
    real_line = ""
    if not d.bond.empty:
        bond = d.bond[d.bond.index >= d.start].dropna()
        bt = M.pct_change(bond)
        real = M.deflate(ge, bond)
        bond_line = (f"The Old School Bond went from {bond.iloc[0]:,.0f} gp to {bond.iloc[-1]:,.0f} gp "
                     f"between {bond.index[0].date()} and {bond.index[-1].date()}, {_pct(bt)}.")
        if not real.empty:
            real_line = (f"Deflated by the Bond over those days, GE500 is {_pct(float(real.iloc[-1] - 1))} "
                         f"and {best_name} — the strongest sector in nominal gp — is "
                         f"{_pct(float(M.deflate(d.series(best_name), bond).iloc[-1] - 1))}.")

    chart_block = "\n".join(
        f"### `{r.filename}` — {r.title}\n\n"
        f"- **Shows:** {r.shows}\n"
        f"- **What viewers should notice:** {r.notice}\n"
        f"- **Claim it supports:** {r.supports}\n"
        f"- **Provenance:** {r.provenance}\n"
        + (f"- **Caveat:** {r.caveat}\n" if r.caveat else "")
        for r in records)

    numbers_block = "\n".join(
        f"| {r.statistic} | **{r.value}** | {r.definition} | {r.date_range} | {r.provenance} |"
        for r in numbers.head(14).itertuples())

    timeline_block = "\n".join(
        f"| {r.date} | {r.market_event} | {r.detail} | {r.candidate_updates_within_45d} |"
        for r in timeline.itertuples())

    sector_block = "\n".join(
        f"| {name} | {_pct(val)} |" for name, val in sector_rows)

    bond_up = not d.bond.empty and bt > 0
    supply = [v for k, v in sector_rows if k in SUPPLY_SECTORS]
    gear = [v for k, v in sector_rows if k in EQUIPMENT_SECTORS]
    apart = bool(supply and gear) and min(supply) > max(gear)
    hooks = _numbered([
        ("\"Everything you burn in RuneScape got more expensive. Everything you equip didn't.\"",
         bool(supply and gear) and min(supply) > 0 >= max(gear)),
        (f"\"Over the last {years:.0f} years, what you use up in RuneScape went {_pct(sup_t, 0)}. What you equip went "
         f"{_pct(eq_t, 0)}.\"", True),
        (f"\"The GE500 says the market fell {_abs_pct(ge_t)}. Count every item in it equally and it rose "
         f"{_abs_pct(ew_t)}. Both are true.\"", ge_t < 0 < ew_t),
        (f"\"A Bond cost {bond.iloc[0]:,.0f} gp in {bond.index[0].year}. In {bond.index[-1]:%B %Y} it cost "
         f"{bond.iloc[-1]:,.0f}. Here's what that did to everything else.\"" if bond_up else "", bond_up),
        (f"\"I built an index of 500 RuneScape items and tracked it for {years:.0f} years.\"", True)])
    titles = _numbered([
        (f"OSRS Supplies Went {_pct(sup_t, 0)}, Gear {_pct(eq_t, 0)}", True),
        ("The Hidden Split in RuneScape's Economy", apart),
        ("Why Your Supplies Cost More But Your Gear Doesn't", sup_t > 0 >= eq_t),
        (f"I Tracked 500 OSRS Items For {years:.0f} Years — Here's What Happened", True),
        (f"The GE500 Fell {_abs_pct(ge_t)}. Weighted Equally, It Rose {_abs_pct(ew_t)}.", ge_t < 0 < ew_t),
        (f"What {years:.0f} Years Of Grand Exchange Data Actually Shows", True),
        ("OSRS Gear Is Not Holding Its Value", eq_t < 0),
        ("The Real Cost Of Playing OSRS, Measured", True),
        ("Your GP Is Worth Less Than You Think", bond_up)])
    directions = "moved in opposite directions" if sup_t * eq_t < 0 else "moved by very different amounts"

    return f"""# Research brief — {story.title_concept}

Generated by `python -m ge500 research packet`. Every number below is computed
from the GE500 database. Nothing here is model-generated.

**Story score:** {story.score.total}/100 · **Confidence:** {story.confidence} ·
**Provenance:** {story.provenance} · **Causal claim:** {story.causal_claim}

**Window:** {story.window[0]} to {story.window[1]} ({years:.1f} years)
**Why this window:** {story.window_rationale}

---

## Working title

> **"{story.title_concept}"**

Use this only if the numbers below still support it when you write the script.

---

## Core finding

Over {years:.1f} years of GE500 history, the two halves of the OSRS economy that
players interact with most {directions}. An unweighted average of
the five **supply** sector indices — herbs, food and potions, runes and ammunition,
raw materials, skilling supplies — returned **{_pct(sup_t)}**. An unweighted average
of the four **equipment** sector indices — melee, ranged, magic and accessories —
returned **{_pct(eq_t)}**. The gap is **{gap_pp:.1f} percentage points**.

The same split shows up in the headline index. GE500, which weights items by how
much trading value flows through them, returned **{_pct(ge_t)}**. GE500 Equal
Weight, which holds the identical 500 constituents but counts each once, returned
**{_pct(ew_t)}**.{" The weighting choice alone flips the sign of the answer." if ge_t * ew_t < 0 else ""}

{bond_line} {real_line}

---

## Why players should care

Players generally expect the opposite of this. The intuition is that consumables
are cheap and stay cheap while powerful gear holds its value. The data says the
consumables you burn every trip went {_pct(sup_t)}, and the gear you save up for
{_pct(eq_t)}.

Two practical consequences, both stated as what the data shows rather than advice:

1. The cost of *doing* content rose {"faster" if gap_pp > 0 else "more slowly"} than the cost of *equipping* for it.
2. A gp balance held since {d.start.year} buys less of nearly everything in this
   dataset, and the Bond comparison suggests the shortfall is larger than nominal
   prices imply.

---

## Key numbers

Every one of these is reproducible; the full list with definitions is in `numbers.csv`.

| Statistic | Value | Definition | Window | Provenance |
| --- | --- | --- | --- | --- |
{numbers_block}

### Every sector over the full window

| Sector | Total return |
| --- | --- |
{sector_block}

Best: **{best_name} {_pct(best_val)}**. Worst: **{worst_name} {_pct(worst_val)}**.

---

## Suggested video structure (9–11 minutes)

| Time | Beat | Content |
| --- | --- | --- |
| 0:00 | Hook | One sentence stating the gap, over the headline chart. |
| 0:40 | The setup | What the Grand Exchange is as a market; that this is {years:.1f} years of daily data. |
| 1:30 | What GE500 measures | Traded-value weighted, 500 items, 2% cap. Say plainly it is not "the value of the economy". |
| 2:30 | The finding | Supplies {_pct(sup_t)} vs equipment {_pct(eq_t)}. Show the headline chart. |
| 4:00 | Is it one sector? | Walk the sector table; show it is systematic, not one outlier. |
| 5:30 | The weighting twist | GE500 {_pct(ge_t)} vs equal weight {_pct(ew_t)}; same items, different answer. |
| 7:00 | The gp angle | Bond price and the deflated series. Be careful with the wording (see caveats). |
| 8:30 | What we can and cannot say | Show the timeline; state explicitly that updates near a move are not proof. |
| 9:30 | Counterarguments | Give the strongest objection honestly (survivorship, turnover weighting). |
| 10:30 | Close | Where to see the data; the site link. |

---

## Hook options

{hooks}

---

## Title options

{titles}

Every one of these is supported by a number in this packet. Do not sharpen any of
them past what the data says.

---

## Thumbnail concepts

1. Two diverging lines on a dark chart, green rising labelled SUPPLIES, red flat/falling labelled GEAR, with "{gap_pp:.0f}pp" set large.
2. A split-screen: a stack of original potion/food iconography on one side, a weapon silhouette on the other, arrow up on the left, arrow flat on the right.
3. Big text "{_pct(ge_t)} vs {_pct(ew_t)}" with the caption "same 500 items".
4. A Bond-shaped graphic with "{_abs_pct(M.pct_change(d.bond[d.bond.index >= d.start]))}" and a downward gp arrow.
5. A clean line chart with a single circled divergence point and the word "WHEN?".

Use original artwork or clearly permitted assets. Do not lift Jagex art.

---

## Charts in this packet

{chart_block}

---

## Timeline

Market dates come from the data. The final column lists candidate OSRS updates
within 45 days. **{E.DISCLAIMER}**

| Date | Market event | Detail | Candidate updates within 45 days |
| --- | --- | --- | --- |
{timeline_block}

---

## Facts, correlations, hypotheses

Keep these three categories separate in the script.

### Facts (measured, reproducible)

- The supplies group returned {_pct(sup_t)} and the equipment group {_pct(eq_t)} over the window.
- GE500 returned {_pct(ge_t)}; GE500 Equal Weight returned {_pct(ew_t)} on identical constituents.
- {best_name} was the strongest sector at {_pct(best_val)}; {worst_name} the weakest at {_pct(worst_val)}.
- {bond_line}

### Correlations (observed together; direction of cause unknown)

- Equipment weakness coincides with a period containing multiple major content
  releases. The timeline lists update dates near the move; none is
  demonstrated to have caused anything.
- The widest breadth divergences cluster in the observed era, which is also the
  only era where breadth is measurable — an artefact of data availability, not
  necessarily of the market.

### Hypotheses (plausible, NOT established by this data)

- **Power creep.** New best-in-slot releases may reduce demand for previous
  best-in-slot items, pushing durable gear prices down over time.
  *Evidence needed:* item-level price paths around dated releases of direct
  replacements, with a control group of unrelated items.
- **Gold supply growth.** Rising gp supply could lift consumable prices faster
  than durable prices.
  *Evidence needed:* an independent measure of gp creation; the Bond price is
  suggestive but is not a clean money-supply series.
- **Consumption scaling.** Higher player throughput at bossing content could
  raise supply demand structurally.
  *Evidence needed:* volume series by sector normalised for player counts, which
  we do not currently have.

---

## Counterarguments — read before scripting

If any of these defeats the headline, change the headline.

1. **GE500 weights by turnover, not by holdings.** With no circulating-supply
   data, traded value is the only market-cap analogue available, but it
   over-weights items that change hands often. A critic can fairly say the
   headline index measures where gp *flows*, not what the economy is *worth*.
   The equal-weight comparison in this packet is the honest answer.
2. **Survivorship bias.** Pre-September-2026 history can only be reconstructed
   for items in today's item list. Anything delisted since is invisible and the
   size of that gap cannot be measured. Every long-run figure here inherits it.
3. **Group averages are a choice.** "Supplies" and "equipment" are unweighted
   means of sector indices we defined. A different sector taxonomy would give a
   different number. {"Each supply sector rose more than any equipment sector" if apart else "Not every supply sector rose more than every equipment sector"} — check the per-sector table before
   defending this.
4. **Nominal versus real.** Almost every headline figure is in gp. If gp itself
   lost value, "supplies rose" partly means "gp fell". The Bond-deflated series
   is included precisely so the video does not have to pretend otherwise.
5. **The Bond is not an exchange rate.** Its real-currency price is set by Jagex,
   redemption is one-way, and its gp price reflects membership demand as well as
   gp supply. Do not say "gp lost X% against the dollar".
6. **Two different sources.** The long history comes from guide prices; the live
   data comes from trade averages. They agree closely for liquid items and
   poorly for illiquid ones, and they disagree most on large-move days.
7. **Constituent turnover.** The index rebalances quarterly, so the basket in
   {d.start.year} is not the basket today. Long-run index returns are chained,
   not a buy-and-hold of one fixed set of items.

---

## What would make this stronger

- A verified update calendar, so the timeline column becomes evidence rather than context.
- An event-study framework: abnormal returns around dated releases with a control group.
- More observed (non-reconstructed) history; the collector has only been running since September 2026.
"""


def _readme(story: Story, records: list[C.ChartRecord]) -> str:
    return f"""# Research packet — {story.title_concept}

Story slug: `{story.slug}`  ·  score {story.score.total}/100  ·  confidence {story.confidence}

## What is in here

| File | Purpose |
| --- | --- |
| `research_brief.md` | The full brief: finding, key numbers, video structure, titles, thumbnails, counterarguments. Start here. |
| `numbers.csv` | The market's main statistics with their exact definition, date range and provenance. |
| `figures.csv` | Every figure behind this story (and, after `research script`, its checks), one per row. |
| `timeline.csv` | Dates where the data changed, plus candidate update dates near them. |
| `sources.md` | Where the underlying data comes from and how to reproduce it. |
| `story.json` | Machine-readable story record including the score breakdown. |
| `charts/` | {len(records)} rendered charts. |

## Rules for using this packet

1. **Every number in the video must come from `numbers.csv` or `figures.csv`.** Do not recompute,
   round differently, or restate a figure from memory.
2. **Do not turn a correlation into a cause.** The timeline lists updates near
   market moves; it does not claim they caused anything, and rows marked
   unverified must be checked before they are quoted.
3. **Say which era the data is from.** Anything before September 2026 is
   reconstructed history, not observed by our collector.
4. **Read the counterarguments section before scripting.** If one of them
   defeats the headline, the headline changes.
"""


def _sources(d: ResearchData) -> str:
    return f"""# Sources and reproduction

## Data sources

| Source | Used for | Period |
| --- | --- | --- |
| OSRS Wiki real-time prices | live collection; all OBSERVED values | Sep 2026 onward |
| OSRS Wiki `/timeseries` history | reconstructed recent history | ~Nov 2025 – Aug 2026 |
| Weirdgloop exchange history | reconstructed long history and the Bond series | {d.start.date()} – Aug 2026 |

Both are community-run public APIs, accessed with a descriptive user agent and
cached locally. No game client is automated and no account data is touched.

## Reproducing every number

```bash
python -m ge500 publish run      # rebuild indices and read models from the locked methodology
python -m ge500 research scan    # rediscover story candidates
python -m ge500 research packet --story <slug>
```

Index mathematics lives in `ge500/analytics/index_engine.py` and is not repeated
anywhere else. The research layer only measures already-published series, so a
figure here can always be traced to a row in `index_values`, `breadth_daily`,
`item_daily_snapshot` or `macro_series`.

## Methodology in one paragraph

GE500 is a traded-value-weighted index of 500 economically significant Grand
Exchange items, capped at 2% per constituent, rebalanced quarterly with a 20%
rank buffer. Eligibility requires 60 days of history, a price on 70% of the
trailing 90 days, at least 10M gp/day of median traded value, and a trailing
daily-return standard deviation no greater than 15%. Armour-set bundles and the
Old School Bond are excluded. Full methodology: `docs/GE500_METHODOLOGY_DRAFT.md`.

## Known limitations that affect this research

- Pre-September-2026 history is reconstructed from today's item list, so items
  delisted since are absent (survivorship bias, magnitude unmeasurable).
- Reconstructed traded value uses `guide_price x volume`, a different estimator
  from the observed figure.
- GE500 weights by turnover, not by holdings; there is no circulating-supply
  data in this game.
"""
