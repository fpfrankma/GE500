"""Renders docs/GE500_METHODOLOGY_DRAFT.md from measured lab results.

The document is GENERATED so that the figures of the lab run come from the run that
produced the artifacts: they are injected from the report dict. Prose describing
rules is static, and so are the few figures quoted from elsewhere: the share of
bundles (4.1) and the source switch (docs/SOURCE_SWITCH_2026-09-30.md).
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from ge500.analytics.index_engine import recommended_config
from ge500.sectors.taxonomy import SECTORS, TAXONOMY_VERSION

VERSION = "0.2-draft"


def render(r: dict) -> str:
    cfg = recommended_config()
    now = datetime.now(timezone.utc)
    g = r.get("ge500_wiki", {})
    lr = r.get("longrun_summary", pd.DataFrame())
    pol = r.get("policy_scores", pd.DataFrame())
    cov = r.get("volume_coverage", pd.DataFrame())
    src = r.get("source_overall", pd.DataFrame())
    sec = r.get("sector_summary", pd.DataFrame())

    def stat(frame, col, idx, default="n/a"):
        try:
            return frame.loc[idx, col]
        except Exception:
            return default

    sector_rows = "\n".join(f"| {name} | {desc} |" for name, desc in SECTORS.items())

    return f"""# GE500 Index Methodology — DRAFT {VERSION}

Generated {now:%Y-%m-%d}Z from the GE500 methodology lab. This is a working
draft for internal review, not a published methodology. Figures are measured,
not illustrative.

GE500 is an unofficial fan project. It is not affiliated with, endorsed by, or
connected to Jagex Ltd.

---

## 1. Objective

GE500 measures the aggregate price level of goods traded on the Old School
RuneScape Grand Exchange. It is designed so that a reader who understands
equity indices recognises the construction, and so that a day's move can be
attributed to identifiable constituents and sectors rather than asserted.

It is explicitly **not** a measure of the cost of playing the game (that is a
separate fixed-basket series) and **not** a measure of the value of the money
supply (see the Old School Bond treatment in §5.3).

## 2. Eligible universe

The universe is every item tradeable on the Grand Exchange, as published by the
OSRS Wiki real-time prices `/mapping` endpoint. An item can enter
once it has enough price history, and drops out at the next rebalance when it no
longer trades enough. Leaving the mapping does not remove it by itself.

### 2.1 Structural exclusions

Applied before any liquidity test, because these items would make the index
measure the wrong thing at any liquidity:

| Reason | Rule | Rationale |
| --- | --- | --- |
| `bundle_double_count` | Items whose examine text declares "A set containing ...", plus name-matched armour/robe sets | Set placeholders trade alongside their own components; including both counts the same goods twice. Measured at ~6% of top-750 traded value. |
| `monetary_instrument` | Old School Bond | Redeemable for membership; it is the gp/real-currency exchange rate. An index of goods prices must not contain the instrument that prices them. Published separately as a macro series. |
| `noted_duplicate` | Items whose name ends in " note" | A second listing of a good already in the universe. |

### 2.2 Liquidity and price-formation criteria

Assessed at each rebalance over a trailing {90}-day selection window ending the
day **before** the rebalance takes effect:

| Criterion | Threshold | Purpose |
| --- | --- | --- |
| Price history | ≥ {cfg.min_history_days} days since first observation | Excludes launch-period price discovery. |
| Trading coverage | priced on ≥ {cfg.min_trading_frac:.0%} of window days | Excludes items that do not trade continuously. |
| Median daily traded value | ≥ {cfg.min_median_tv:,.0f} gp | Liquidity floor. Non-binding in practice (see §4.2) — it is a safety net, not the selector. |
| Price-formation quality | trailing daily-return standard deviation ≤ {cfg.max_daily_vol:.0%} | Excludes items whose price series is dominated by thin or manipulated prints. |
| Recent price | a price within the last 7 days | An item with no recent price cannot enter or re-enter. |

## 3. Data sources and representative price

### 3.1 Sources

| Source | Content | Role |
| --- | --- | --- |
| OSRS Wiki real-time prices | Trade-derived instant-buy and instant-sell averages plus volumes: RuneLite clients only until 2026-09-30, Jagex (all game clients) since | Primary. All OBSERVED index values. |
| Weirdgloop exchange history | Official in-game GE guide price daily since 2015; daily volume from 2019 | Historical reconstruction only, in its own table, never merged into observed series. |

**Source panels.** On 2026-09-30 the wiki feed changed population: before, the
trades RuneLite clients reported (a sample); after, Jagex data for every game
client (the census). Prices are continuous across the change (cross-sectional
median 2-day return across it: −0.04%, 52nd percentile of the prior 90 days).
Volumes are not: the median item's unit volume rose 1.38×, bot-farmed goods
~3×, a few items fell. Rule: price-derived quantities may span the change;
volume-derived ones (selection ranking, weights, liquidity floors and tiers,
volume ratios, activity totals) are computed from one panel's days only — at a
rebalance, the newest panel with at least 30 days in the 90-day window. The
changeover day (2026-09-30, half of each) feeds neither. Registry:
`ge500/source_panels.py`; measurement: `python -m ge500 source report`.

### 3.2 Representative price

For each item-day the index uses a **blended daily price**: the volume-weighted
blend of the day's two side averages,

```
P = (avg_high * vol_high + avg_low * vol_low) / (vol_high + vol_low)
```

falling back to whichever side traded when only one did, and to the mean of the
available side averages when both volumes are zero.

This is deliberately **not** called a VWAP. It would equal a true daily
volume-weighted average price only if the source's side averages were
themselves unit-weighted across every trade, which the source does not
guarantee.

The "high"/"low" fields are averages of instant-buy and instant-sell
transactions. They are not an order-book bid and ask and are never described as
such.

### 3.3 Traded value

```
traded_value = avg_high * vol_high + avg_low * vol_low
```

For historically reconstructed periods only, where the wiki feed does not
reach, traded value is estimated from Weirdgloop as `guide_price * volume`.
This is a **different estimator** and periods using it are labelled
accordingly (§9).

## 4. Selection and weighting

### 4.1 Ranking

Eligible items are ranked by **median daily traded value over the trailing
{90}-day selection window**. Median, not mean, so that a single large day
cannot buy an item a place in the index.

### 4.2 Constituent count

The target is **{cfg.universe_size}** constituents. The measured basis for this
choice: index behaviour is nearly invariant to the count once the largest few
hundred items are included (see the `n_250` / `n_750` / `n_1000` rows in the
long-run results), so the number is chosen for brand continuity and coverage
rather than because the data demands it. The count is a stated design choice
and the methodology does not pretend otherwise.

A **rank buffer of {cfg.buffer:.0%}** applies: an incumbent is retained while it
ranks within {1 + cfg.buffer:.0%} of the target count, and a non-incumbent
enters when it ranks inside {1 - cfg.buffer:.0%} of it. Incumbents are seated first, then those
newcomers in order of rank while seats last; seats still empty after that go to
the best-ranked items left. This reduces membership churn caused by rank noise
near the boundary.

### 4.3 Weighting

Weights are proportional to median daily traded value over the selection
window, then **capped at {cfg.cap:.1%}** per constituent, with the excess
redistributed proportionally among uncapped constituents until no weight
exceeds the cap.

Traded-value weighting is used because RuneScape items have no float or share
count, so no true market capitalisation exists. Traded value is the honest
analogue: it measures economic significance, and moving an item's weight
requires moving real volume, which is expensive.

A sector has fewer members, so its cap is the larger of {cfg.cap:.1%} and 1.5 divided by
the number of members at that rebalance. Which sectors are published at all is
decided by how many eligible items they have at the start of the wiki data, and
applies to their whole history.

An item whose price moved so far that the circuit breaker (6.2) is still catching
up on the day before a rebalance is not admitted at that one. It would bring the
rest of a move from before it joined into the index.

Where the source of the reconstructed history reported no volume for a day, that
day counts as unknown, not as a day without trade. An item needs a reported volume
on {cfg.min_trading_frac:.0%} of the days in the window.

## 5. Index calculation

### 5.1 Divisor and continuity

Between rebalances the index is buy-and-hold on fixed index shares:

```
shares_i    = w_i * L / P_i(t0)            (set at each rebalance)
Index(t)    = L * SUM_i shares_i * P_i(t) / SUM_i shares_i * P_i(t0)
```

where `L` is the index level carried forward from the instant before the
rebalance. Chaining the new basket off the previous level is the divisor
adjustment: **a change of constituents or weights can never by itself move the
index.**

### 5.2 Base date and value

The index is set to **1000.00** on the day before its first effective period.

### 5.3 Sectors

Every index-eligible item carries exactly one primary sector under taxonomy
`{TAXONOMY_VERSION}`. Sub-industries are descriptive detail beneath that single
sector, never a second sector.

| Sector | Definition |
| --- | --- |
{sector_rows}

Combat equipment is split by the style a piece is built for rather than kept as
one sector: measured on live data a single combat-equipment sector carries the
large majority of traded value, which would make GE500 and that sector the same
series and destroy any sector-rotation signal.

Classification is produced by an ordered, first-match-wins rule set over item
names, overridden by explicit human review, which also reads the examine text,
for the items that carry index weight. Each label stores its method, confidence and review status,
and items whose examine text genuinely does not establish an economic role are
recorded as ambiguous rather than assigned a sector by guesswork.

## 6. Missing and anomalous prices

**The raw item price displayed anywhere on the site is never modified by any of
this. These rules govern only the price at which the index values a
constituent.**

### 6.1 Missing prices

A constituent that stops trading holds its last known price for valuation
(never zero, and never dropped mid-period), and is removed at the next
rebalance because it fails the recent-price and coverage tests. The share of
index weight being valued on a stale price is computed with every run; the site
doesn't show it yet.

### 6.2 Anomalous prices — circuit breaker

The OSRS tail contains items that print moves of several thousand percent on
apparently real volume. Left untreated these dominate any broad index.

The valuation price follows the market price with a **daily speed limit** of
±{cfg.winsorize_daily:.0%}:

```
Pv(t) = Pv(t-1) * (1 + clip( P(t)/Pv(t-1) - 1, -L, +L ))
```

Consequences, all of them intended:

* A genuine repricing larger than the limit is **admitted in full over
  consecutive days** rather than permanently suppressed, so a real
  update-driven move still reaches the index.
* A one-day spike larger than the limit is never fully admitted, and unwinds by
  itself when the price returns. A spike within the limit passes, both ways.
* A single constituent can move the index by at most `weight × L` on any day,
  with the weight it has on that day, which can have drifted above the cap.
* It uses no future information: nothing that happens later changes the value of
  a day.

A hard winsorization at the same limit was rejected because it clips a genuine
repricing permanently; a confirmation rule using the following day's price was
rejected because it can only be implemented as a revised or lagged index.

## 7. Rebalancing

| Item | Rule |
| --- | --- |
| Frequency | {cfg.rebalance} (quarterly), effective at the period start |
| Information cutoff | Data dated ≤ (effective date − 1 day) only |
| Weights | Reset to capped targets at each rebalance; drift freely between |
| Newly released items | Ineligible until {cfg.min_history_days} days of history and the coverage test are satisfied; no exception for size |
| Removed / delisted items | Held at last price to the period end, then dropped; the divisor absorbs the removal |
| Emergency removal | None. An item that loses GE tradeability mid-period is held at its last price like any other that stops trading |

## 8. No-lookahead guarantee

Selection, weighting and eligibility at a rebalance effective date T use only
data dated ≤ T−1. This is enforced by a truncation-equivalence test: the index
computed on data truncated at any date T is identical, value for value, to the
full-history index restricted to dates ≤ T. A companion test verifies that
tampering with data after T cannot change any constituent set on or before T.

## 9. Historical provenance

Index values carry a provenance tier and must be displayed with it:

| Tier | Meaning | Applies to |
| --- | --- | --- |
| `OBSERVED` | Computed from rows this project's collector fetched from the live feed (including its 72-hour/7-day heal windows). A day that contains any backfilled row is not observed. | From the collector's start date onward. |
| `RECONSTRUCTED` | Computed from a source's own contemporaneous history using the full methodology, including traded-value weights. | From {r.get('tv_start', 'n/a')} to the collector start. |
| `BACKCAST` | The full methodology is **not** reconstructible (no volume data), so a substitute weighting must be used. | Before {r.get('tv_start', 'n/a')}. |

### 9.1 Why the boundary sits where it does

Weirdgloop volume coverage by year:

{cov.to_markdown(index=False) if len(cov) else '_not measured_'}

Traded-value weighting cannot be computed for a period whose volume is absent.
No volume figure is ever imputed to extend the series.

### 9.2 Survivorship bias — unresolved

Historical prices can only be requested for items that are in **today's**
mapping. Any item that was tradeable historically and is not tradeable now is
absent from every reconstructed and backcast value. The size of that gap cannot
be measured from our data, only bounded from below by items still listed whose
price history has already stopped.

This is why no pre-collector value is called an observation. A reconstructed
series answers "what would this methodology have reported, given the items that
still exist?" — which is not the same question as "what did the market do?"

### 9.3 Source agreement

{src.to_markdown(index=False) if len(src) else '_not measured_'}

## 10. Known limitations

1. Survivorship bias in all pre-collector history (§9.2), unquantified.
2. Reconstructed traded value uses a different estimator (`guide_price × volume`)
   from observed traded value.
3. The {cfg.min_history_days}-day seasoning rule is shorter than would be ideal
   for a market with frequent content releases; a longer rule cannot yet be
   validated against enough history.
4. Sector labels for a minority of recently released items rest on examine text
   that does not clearly establish an economic role; these are flagged
   ambiguous rather than silently assigned.
5. Traded value in this market is heavily concentrated in durable combat
   equipment. A traded-value-weighted index is therefore dominated by that
   activity, which is a true statement about the market and a limitation on
   reading GE500 as "the cost of everything".

## 11. Methodology versioning

This document is version `{VERSION}` and governs taxonomy `{TAXONOMY_VERSION}`.
Any change that alters how index values are computed requires a version bump and
a dated change note. Every publication rebuilds all series from the collected
data. The same data and the same version give the same values, but a gap that is
filled later, or a new version, can change past days, and earlier publications
are not kept. Baskets with their weights are stored for the period of the wiki
history; for the years before it only the index values are.

| Version | Date | Change |
| --- | --- | --- |
| 0.1-draft | September 2026 | First version |
| 0.2-draft | 25 December 2026 | Items still catching up on a jump wait for the next rebalance. Days without a reported volume count as unknown in the reconstructed history. The cap of a sector follows the number of its members at each rebalance |
"""
