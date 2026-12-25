# Flipping: what the data actually says

A measured answer to "how much GP can flipping make, and how fast can it reach
billions." Every number here comes from code in `ge500/flip/` run against the
collector's own database. Nothing is estimated, quoted from a guide, or
extrapolated from a single good trade.

> **Data vintage.** The figures below come from runs in September 2026, on
> wiki data from before the feed's 2026-09-30 source switch (the RuneLite
> panel; see `SOURCE_SWITCH_2026-09-30.md`). No saved output in this repository
> reproduces them; re-run the commands at the end against your own database.
> Fill capacity on the post-switch (Jagex) panel will differ, because the median
> item's recorded volume rose about 1.4x at the switch.

> **Correction, 2026-12-24. The profit figures on this page used half the real tax.** The
> runs charged a sale tax of 1%. The real rate has been
> [2% since 2025-05-29](https://oldschool.runescape.wiki/w/Grand_Exchange#Tax),
> so each sale kept about one percentage point too much, which is a large share
> of a typical margin. The test also bought and sold at fractions of a coin and
> counted Bonds, which can't be resold without a fee. The code is fixed: the tax
> is right for each date, prices are whole coins, and Bonds are left out. The
> figures have not been measured again yet. Until they are, read the tables for
> their shape (what saturates, which rules help), not for how much you would earn.

## The short version

**Flipping profit is bounded by Grand Exchange offer slots and four-hour buy
limits, not by your bankroll.** Measured out-of-sample over seven days of
five-minute bars, a members account working eight slots earns about **75k gp per
hour** while actively re-quoting, and that number is *identical* whether you
start with 50M or 50B.

```
capital  items gp_per_hour gp_per_day
   1.0M      8       20.4k     490.3k
   5.0M      8       31.4k     753.5k
  10.0M      8       45.1k       1.1M
  50.0M      8       80.3k       1.9M
 100.0M      8       80.3k       1.9M     <- saturated
   1.00B     8       80.3k       1.9M
  50.00B     8       80.3k       1.9M
```

Capital stops mattering at about **36M gp**. Past that, the eight slots are full
and every item in them is already buying its full four-hour limit. A thousandfold
increase in bankroll buys exactly zero additional gold per hour.

### What that means for "billions"

At the measured out-of-sample rate, reaching **1B gp from flipping alone**:

| hours/day actively re-quoting | gp/day | days to 1B | |
|---|---|---|---|
| 2 | ~0.15M | ~6,700 | 18 years |
| 4 | ~0.30M | ~3,300 | 9 years |
| 8 | ~0.60M | ~1,700 | 4.6 years |
| 24 (unattended, unrealistic) | ~1.8M | ~550 | 1.5 years |

Flipping does not compound past 36M, so these are straight-line, not
exponential. That is the central result of the flipping study.

## Why quoted margins mislead

`python -m ge500 flip screen` prints the two lists side by side:

```
=== top quoted margins (before persistence screening) ===
                    name  low_price  high_price quoted persists verdict
               Onyx ring  1000000.0   1797324.0  7.79B      NaN    TRAP
            Uncut zenyte 19503000.0  20457690.0  7.50B       0%    TRAP
           Onyx bracelet  2473261.0   2750000.0  2.49B      NaN    TRAP
         Fried mushrooms      501.0     99000.0  1.27B       0%    TRAP
      Skills necklace(4)    13110.0    100000.0 858.9M      94%    TRAP

  10 of the top 10 quoted margins do not survive persistence screening.
```

A quoted margin is the difference between the last instant-buy and the last
instant-sell observation. Those two prints can be hours apart and one unit deep.
Onyx ring "offers" 7.79B per buy limit because somebody once instant-bought one
at 1.8M. You cannot trade it. Of 4,061 items with a positive quoted margin,
**107 survive persistence screening** — margin positive in at least 80% of bars,
two-sided flow in at least half.

The items that do survive are unglamorous and familiar: revenant ether, blood /
death / nature / cosmic / soul runes, Zulrah's scales, steel cannonballs, demon
tear. The model was given no prior about what OSRS players flip; it rediscovered
the real universe from flow data alone, which is the strongest evidence the fill
model is not fantasising.

## How the simulation works

### The fill model is the whole ballgame

We never see the order book. Per five-minute bar per item we see the average
price and unit count of instant-buy and instant-sell transactions. A flipper is
the counterparty to those trades, so:

- a **buy** offer at P fills in a bar where someone instant-sold at an average
  at or below P;
- a **sell** offer at Q fills in a bar where someone instant-bought at an
  average at or above Q.

Quantity is capped by **participation** (default 10% of observed flow — you are
not the only flipper), the **four-hour buy limit**, and your cash. Participation
is the main safety dial; every result should be quoted with it stated.

Ways this is optimistic, all of which inflate results: bar averages mean half
the flow traded at worse prices than our benchmark; queue position is ignored;
the offer is assumed already standing when flow arrives.

### Offers accumulate; they are not single-bar events

A Grand Exchange offer is placed once at a fixed price and fills gradually until
it completes or you cancel. The engine models this as a state machine
(IDLE → BUYING → SELLING). An earlier version treated a flip as a single-bar
fill and understated throughput by roughly an order of magnitude.

### Four rules that turned a losing strategy into a working one

The naive version — quote both sides every bar, hold until filled — lost
**32.4M gp over 21.5 hours**, with 731 of 867 items stuck holding inventory.
That is textbook adverse selection: your buy only fills when the price is
falling. Each fix below is something a human flipper actually does.

1. **Spread gate.** Never open a flip into a spread that cannot pay the 2% sale
   tax (1% in the runs below). This was the single largest source of losses.
2. **One flip in flight per item.** Buying while already long is how the naive
   version accumulated thousands of unsellable units.
3. **Exit-liquidity gate.** Do not buy an item that has not shown, over the
   trailing three hours, the instant-buy flow you need to sell it. Items with
   50+ round trips made +4.25M; the 52 items that bought and never sold lost
   −3.63M. This gate is the difference.
4. **Time stop.** Dump what has not sold in four hours. An unsold position is
   not a flat position, it is a loss you have declined to book.

### Mark-to-market is not optional

Leftover inventory is valued at the last instant-sell benchmark net of tax, and
items are ranked on **total** profit (realised + unrealised). Ranking on
realised profit alone lets an item look excellent while its losses sit
unbooked in the inventory.

## Validation

### No lookahead, mechanically enforced

Every quote for bar *t* is derived from bars strictly before *t*. This is not a
claim, it is a test: `tests/test_flip.py` runs the backtest on data truncated at
bar T and asserts the result matches the full run's first T bars exactly, over
five random seeds. A second test multiplies all bars after 150 by ten and
asserts the first 149 bars of the equity curve are unchanged. If any decision
ever consulted a future bar, extending the data would change the past.

### Walk-forward, not in-sample

`python -m ge500 flip validate` picks the basket on the first half of the window
and scores it on the second half. Selecting on measured performance and then
quoting that same number is the standard way a flipping backtest lies.

This test earned its keep. On a two-day window, ranking purely on gold-per-hour
selected **Black chinchompa**, which made 8,812 gp/hour in the selection window on a 43% win
rate, then lost 19,613 gp/hour in the next one. A high rate earned from few
lucky trips does not repeat; a high win rate does. `allocate()` now requires a
60% win rate and five round trips, and the filter is applied to the selection
window only.

### Participation is a real constraint, not a knob to turn up

Before the win-rate filter, out-of-sample performance *inverted* as size grew:

```
 part  train gp/h   TEST gp/h
   5%      65,997      42,373
  10%      80,125      46,425
  20%     118,899      28,639
  30%     193,643    -128,463
  50%     384,460    -603,058
```

In-sample results improved monotonically with assumed size while out-of-sample
results collapsed. That is the market saying it cannot absorb you.

With the win-rate filter in place and seven days of data, the inversion is gone
— out-of-sample now tracks in-sample and all eight picks survive:

```
 part    in-sample  OUT-OF-SAMPLE    per day   held up
   5%       72.4k/h         54.0k/h      1.3M 8/8
  10%       83.1k/h         75.0k/h      1.8M 8/8
  20%       94.1k/h         81.8k/h      2.0M 8/8
  30%      107.6k/h         83.8k/h      2.0M 8/8
  50%      120.0k/h         91.1k/h      2.2M 7/8
```

The gap between the two columns never closes, though: assumed size always
flatters the selection window more than the live one. Treat any result quoted at
high participation with suspicion, including ours.

## The other lane: can position trading absorb billions?

If market making saturates at about 36M, the obvious question is whether holding for
days can deploy more. `ge500/flip/swing.py` tests this over the dense two-sided
daily history (2025-01 to 2026-09, 1.2M bars, 3,359 items).

The decisive move is separating **directional alpha** from **execution cost** by
running each signal under three execution models: `cross` (market orders both
ways), `mid` (both legs at the midpoint), and `patient` (limit orders both ways).

```
    signal     exec       final     total      CAGR    maxDD  trips   win
 reversion    cross         49M    -50.9%    -34.2%   -50.9%    455  0.37
 reversion      mid        124M     23.8%     13.4%   -20.5%    429  0.51
 reversion  patient        149M     48.8%     26.4%   -13.3%    386  0.71
  momentum    cross          0M   -100.0%    -99.7%  -100.0%   1557  0.30
  momentum      mid          0M    -99.7%    -96.8%   -99.8%   1532  0.47
  momentum  patient        158M     58.5%     31.2%   -82.3%   1906  0.67
    spread    cross          0M   -100.0%   -100.0%  -100.0%    710  0.16
    spread      mid          1M    -99.3%    -94.8%   -99.7%   2135  0.56
    spread  patient      1,560M   1460.4%    405.9%    -9.1%   2356  0.90
```

Read the `mid` column. **Momentum and spread signals have no directional alpha
at all** — they lose 99% when you strip the spread out. They only appear
profitable under `patient` execution because they are earning the spread, not
predicting the move. Mean reversion is the one signal with genuine directional
content, and it is modest: 13.4% CAGR before execution costs.

The obvious conclusion — "use the spread signal with patient execution, turn
100M into 1.56B" — is wrong, and the way it is wrong is instructive.

### The Mint cake problem

43.5% of that 1.45B profit came from a single item. Mint cake normally trades 33
units a day at a 4% spread. On 2026-02-23 it traded 31,642 units with an
instant-sell average of 80,828 and an instant-buy average of 231,982 — a 187%
intraday range on real volume. The simulation bought 3,164 units at the low and
sold them the next day at 220,437.

Those are real bars, not a bug. But "patient execution" on such a day means
assuming your limit buy sat at the bottom of a 187% range while the item was
spiking. That is not passive execution, it is being on the right side of a
stampede. `max_capture_vs_typical` now caps assumed capture at twice the item's
own trailing median spread, which removes those days without removing the item.

With the cap applied, the strategy still works and still refuses to scale:

```
     start       final  multiple     gp/day    maxDD   top1  names
       10M        420M    41.98x      0.66M   -31.6%  18.1%    267
      100M        494M     4.94x      0.64M   -29.4%  18.8%    268
    1,000M      1,474M     1.47x      0.77M   -12.8%  25.8%    266
   10,000M     10,380M     1.04x      0.61M    -3.8%  16.6%    259
```

**~0.6–0.8M gp/day, flat across a thousandfold range of capital.** Year by year,
with identical parameters: 2025 +21.4%, 2026 +30.6%.

## Two independent methods, one answer

| method | data | horizon | fills | result |
|---|---|---|---|---|
| market making | 5-minute bars, 168h | minutes | explicit flow model | ~1.8M gp/day |
| position trading | daily bars, 20 months | days | patient + anti-trap cap | ~0.7M gp/day |

Different data, different horizons, different engines, same conclusion: **gold
per day is roughly flat in capital, somewhere around 1M.** That agreement is the
strongest result in this document, because the two methods share almost no code
and could easily have disagreed.

## What this tool will not do

It does not touch the game, automate a client, read memory, or interact with an
account. It is decision support computed from the OSRS Wiki's public real-time
prices API. Every number it prints is measured from observations; it never
asserts what an item "should" be worth.

## Commands

```
python -m ge500 flip screen                  quoted vs persistent vs backtested
python -m ge500 flip backtest --hours 48     per-item market-making simulation
python -m ge500 flip basket --capital 30e6   which eight slots to work
python -m ge500 flip validate                walk-forward: pick on A, score on B
python -m ge500 flip swing                   daily position trading by execution model
```

## Honest limitations

- **The five-minute window is seven days.** 3.28M bars over 4,404 items, split
  into 3.5 days of selection and 3.5 days of scoring. On a two-day window the
  same measurement ranged 30k–80k gp/hour depending on where the window fell, so
  treat 75k as a central estimate rather than a forecast. It stabilises further
  as the collector accumulates history; nothing else needs to change.
- **No queue position.** Two flippers quoting the same price do not both fill.
  The 10% participation cap is a crude stand-in for competition.
- **No price impact.** Your own buying is assumed not to move the price. At 10%
  participation that is roughly defensible; at 50% it is not, which is part of
  why out-of-sample collapses there.
- **Two-sided daily data starts in 2025.** Earlier years exist in
  `daily_prices_weirdgloop` but carry a single price with no instant-buy /
  instant-sell split, so a spread-paying backtest cannot honestly run on them.
- **The swing result rests on one execution assumption.** `patient` assumes
  every limit order fills within the day. The anti-trap cap bounds the damage
  but does not eliminate the assumption.
