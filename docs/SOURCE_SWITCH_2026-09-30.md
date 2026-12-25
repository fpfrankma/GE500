# The 2026-09-30 source switch

On 30 September 2026 the OSRS Wiki real-time prices API changed what it
measures. Before, its trades came from **RuneLite clients only**, which is a
large sample. After, they come from **Jagex and cover every game client**, which
is the full census. The wiki also published API **v2**. v1 is still served but
"may be removed in the future".

The URL didn't change, but the population behind it did. This note records what
we measured and the rules GE500 follows as a result. The comparison of the two
populations comes from `python -m ge500 source report` (CSVs in
`output/source_switch/`); re-run it as the Jagex panel grows. The refinement
counts are the output of `source refine`, the timeline is from the probes it
lists, and the figures under Rules (373 flagged items, the 0.64–1.25 band) were
single queries at the time, with no command to repeat them.

## Timeline (UTC, probed against v2 on 2026-10-18)

| When | What the source served |
|---|---|
| to 2026-09-30 06:59 | integer averages at RuneLite volume levels |
| 07:00 | averages start carrying decimals (hourly 07:00: 1,999 fractional fields), with volume still at the RuneLite level (the 07:00 and 08:00 hours are within 4–8% of the day before) |
| 10:05–12:20 | almost nothing: 5m blocks are empty or hold ≤6 items, except one 10:10 block with 679. The **11:00 hour is permanently empty**; the 10:00 and 12:00 hours are partial. This was the weekly game update. |
| 12:25 onward | the Jagex feed. By 17:00, hourly volume runs ~1.7–2× the same hour a day earlier |

Registry: `ge500/source_panels.py`. `runelite` ends at 10:05Z, `jagex` starts
at 12:25Z, and anything touching the gap is `transition`. At hourly resolution
the 10:00, 11:00 and 12:00 hours are transition. The daily window opening
2026-09-30 is transition too, because it's half of each panel.

The collector recorded every interval the source had. The empty 11:00 hour and
the empty 5m blocks logged failures (zero parseable rows) until they aged out of
the self-heal windows. That is noise, not lost data.

## What changed in the data

Windows: RuneLite 2026-09-02..09-29 (28 days) vs Jagex 2026-10-01..10-18
(18 days).

**Prices are continuous.** The cross-sectional median 2-day log return of
1,510 liquid items (≥10M gp/day), from the last RuneLite day to the first Jagex
day, is **−0.04%**. That's the **52nd percentile** of the prior 90 days (p5..p95
−0.55%..+0.14%), and the median absolute move was 2.09% vs 2.15% normally. Index
levels therefore chain across the switch without a re-link.

**Volumes are not, and the change isn't one factor.**

- Market median daily units **×1.89**, traded value **×1.34**. Items traded per
  day went from 4,154 to 4,216.
- Per-item unit-volume ratio (4,037 items): p10 1.03, p25 1.20, **median 1.38**,
  p75 1.69, p90 2.26, p95 2.91. 91% of items rose.
- Largest ratios among items trading >100M gp/day: Guthixian temple teleport
  5.6×, Emerald necklace 4.5×, Sapphire necklace 4.3×, Feather 3.1×, Fire rune
  3.0×, Air rune 3.0×, Air orb 2.6×. Smallest: Dragon limbs 0.63×, Varrock
  teleport tablet 0.72×, Sea turtle 0.82×.
- Spreads widened. The median relative side-average gap went 0.266 → 0.363 for
  items under 1M gp/day, and 0.016 → 0.018 above 1B. The instant-buy share of
  volume went ~0.47 → ~0.52 in every liquidity bucket.

A plausible reading, NOT established: RuneLite's share of trading differs by
item. It's lowest for goods produced and sold by non-RuneLite clients (bots on
runes, feathers and crafted jewellery), so those gained the most when the
census replaced the sample. Whatever the cause, the p10–p90 spread of 1.03–2.26×
rules out rescaling old volumes by one number.

**Precision.** v1 rounds averages to whole gp, while v2 keeps two decimals. On a
5 gp rune, rounding alone is up to 10% of the price.

## Rules GE500 now follows

1. **Collector on API v2** (`GE500_API_BASE` default). JSON floats are parsed as
   `Decimal`, so the decimals reach the numeric columns exactly. `/timeseries`
   uses `lookback`, and every response's timestep is checked against the target
   table, because the source doesn't guarantee it. The still-open newest point
   is dropped so it can't pre-empt the completed `/24h` observation. `/24h`
   isn't documented for v2, but v2 serves it.
2. **Precision refinement** (`python -m ge500 source refine`). Rows ingested
   through v1 after 07:00Z on 2026-09-30 got v2's decimals, only where the v2
   row is provably the same observation: identical volumes, and each price NULL
   in both or within 0.5 gp. Updated rows carry `refined_at`. The v1 payloads
   stay in `raw_payloads`, and the v2 payload behind each update is archived
   alongside. This is the only change an observed row may ever receive.
   Result: daily 70,377 rows, hourly 805,517 and 5m 2,163,012 refined
   (5,864 intervals). 7.99M rows were already exact, with **0 mismatches** and
   0 rows missing at the source.
3. **Volume statistics never mix panels.** Price-derived quantities (returns,
   index levels, volatility, coverage) may span the switch. Volume-derived
   quantities are computed from one panel's days only:
   - *Index selection and weights* (`simulate(..., volume_panels=True)` for all
     wiki data): each rebalance uses the newest panel with ≥30 days in its 90-day
     window, so the 2026-11-27 rebalance ranks on the 57 Jagex days from Oct 1 to
     Nov 26. Weirdgloop runs are untouched, since their volume is the game's own.
   - *Item snapshot*: the 90-day medians behind liquidity tiers come from the
     latest day's panel once it has 7 days. `volume_ratio_30d` (the site's
     "unusual volume" screen) is published only when its baseline is from the
     same panel as the day it judges. Before this fix the screen flagged 373
     items on 2026-10-17.
   - *Trading activity* (`ACTIVITY_GP_7D`): the 7-day mean restarts at the
     switch and skips the changeover day. Each row carries its `panel`, and the
     site labels it.
   - *Flip tool*: 5m windows keep only the newest panel's bars. The swing lane
     (daily history since 2025) warns that it spans the switch.
4. **Detection.** `python -m ge500 health` reports the current panel. It warns
   when the median daily unit volume of the last 3 days leaves 0.6–1.5× of the
   same-panel trailing 28-day median. Over the year before the switch that ratio
   stayed in 0.64–1.25; the switch hit 1.64 on its second day. If it ever warns
   with no registered change, check RS:REALTIME and add a panel.

## What this means for findings

- Volume or traded-value comparisons **across** 2026-09-30 are invalid. That
  includes "activity rose 40% in October", which was the switch, not the market.
- Research findings built on wiki volumes before the switch remain valid inside
  the RuneLite panel, which carries no level break. They describe RuneLite
  users' trading, weighted toward what those users trade.
- Weirdgloop volume (official game data, our copy ends 2026-09-08) is
  unaffected.
