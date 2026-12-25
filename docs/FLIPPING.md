# Flipping: what the data actually says

A measured answer to "how much GP can flipping make, and how fast can it reach
billions." Every number here comes from code in `ge500/flip/` run against the
collector's own database. Nothing is estimated, quoted from a guide, or
extrapolated from a single good trade.

> **When this was measured.** On 2026-12-25, with the real sale tax (2% since
> 2025-05-29), whole coins and without Bonds: the five-minute figures over
> 2026-12-18 to 12-25, the daily ones over 2025-09-01 to 2026-12-24. The
> commands at the end give the figures of your own database and week, so expect
> others. Where a passage says "in September", the run is older and charged half
> the tax; it is there for the lesson, not for the amount.
>
> **What changed.** An earlier version of this page was measured with a tax of 1%
> and an engine whose sales could exceed our share of the trade. The profit per
> hour turned out higher than it said, on a week with 1.4 times the recorded
> volume, but it needs far less capital than it said, and the claim that mean
> reversion predicts prices did not hold.

## The short version

**Flipping profit is bounded by Grand Exchange offer slots, four-hour buy limits
and how much others trade, not by your bankroll.** Eight slots picked on the first half of a week
earned about **107k gp per hour** in the second half, at 10% of the observed
trade and re-quoting around the clock. More gold does not raise it. The basket
below was picked and measured on the same 48 hours, so it is a little kinder:

```
capital  items gp_per_hour gp_per_day
   1.0M      8       60.8k       1.5M
   5.0M      8      116.0k       2.8M     <- saturated
  10.0M      8      116.0k       2.8M
  50.0M      8      116.0k       2.8M
   1.00B     8      116.0k       2.8M
  50.00B     8      116.0k       2.8M
```

The eight slots have use for about **3.1M gp**. Past that, every item in them
already trades as much as its four-hour limit, or our share of its trade, allows.

**What fills those slots is one coin of margin.** Ancient essence at 12 and 13,
the elemental runes at 5 and 6, pure essence and feathers at 2 and 3. A sale
below 50 gp pays no tax, because 2% of it rounds down to nothing, and millions of
them change hands. It is also where every other flipper quotes the same two
prices, and this test knows nothing about the queue in front of you. Ancient
essence alone is 45% of the basket. Read the rate as what is there to be shared,
not as what you will get.

### What that means for "billions"

At the measured out-of-sample rate, reaching **1B gp from flipping alone**:

| hours/day actively re-quoting | gp/day | days to 1B | |
|---|---|---|---|
| 2 | ~0.21M | ~4,700 | 13 years |
| 4 | ~0.43M | ~2,300 | 6 years |
| 8 | ~0.86M | ~1,200 | 3 years |
| 24 (unattended, unrealistic) | ~2.6M | ~390 | 1 year |

Flipping does not compound once the slots are full, so these are straight-line,
not exponential. That is the central result of the flipping study.

## Why quoted margins mislead

`python -m ge500 flip screen` prints the two lists side by side:

```
=== top quoted margins (before persistence screening) ===
                    name    low_price   high_price quoted persists verdict
            Uncut zenyte   15111222.0   16000000.0  5.69B       0%    TRAP
           Onyx bracelet    1700000.0    2300000.0  5.54B       0%    TRAP
                  Zenyte   15350000.0   16125000.0  4.98B       0%    TRAP
             Onyx amulet    1750000.0    2288460.0  4.93B     100%    TRAP
      Silver bolts (p++)        294.0     100000.0  1.07B     100%    TRAP

  20 of the top 20 quoted margins do not survive persistence screening.
```

A quoted margin is the difference between the last instant-buy and the last
instant-sell observation. Those two prints can be hours apart and one unit deep.
Uncut zenyte "offers" 5.69B per buy limit because two people were in a hurry at
different moments. An item whose margin was positive every time it traded, like
the onyx amulet, is still a trap when it hardly trades on both sides. Of 4,081
quoted items, **190 survive persistence screening**: margin positive in at least
80% of bars, two-sided flow in at least half of all intervals, also counting
those in which nothing traded.

The ones that do survive are unglamorous: runes, essence, feathers, bolts, logs,
flax, vials. The model was given no prior about what OSRS players flip.

Surviving the screen is not enough either. Working all 1,173 items that traded
over the last 48 hours loses 46.7M in total, and only 619 of them make money.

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

The naive version — quote both sides every bar, hold until filled — in September lost
**32.4M gp over 21.5 hours**, with 731 of 867 items stuck holding inventory.
That is textbook adverse selection: your buy only fills when the price is
falling. Each fix below is something a human flipper actually does.

1. **Spread gate.** Never open a flip into a spread that cannot pay the 2% sale
   tax. This was the single largest source of losses.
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

This test earned its keep. In September, on a two-day window, ranking purely on gold-per-hour
selected **Black chinchompa**, which made 8,812 gp/hour in the selection window on a 43% win
rate, then lost 19,613 gp/hour in the next one. A high rate earned from few
lucky trips does not repeat; a high win rate does. `allocate()` now requires a
60% win rate and five round trips, and the filter is applied to the selection
window only.

### Participation is a real constraint, not a knob to turn up

Before the win-rate filter, in September, out-of-sample performance *inverted* as
size grew: from 46k gp/hour at 10% of the flow to a loss of 603k at 50%, while
the selection window looked better with every step. That is the market saying it
cannot absorb you.

With the filter and seven days of data the inversion is gone, but so is the gain
from size:

```
 part    in-sample  OUT-OF-SAMPLE    per day   held up
   5%       91.2k/h         89.9k/h      2.2M 8/8
  10%      119.5k/h        107.4k/h      2.6M 7/8
  20%      141.3k/h        124.3k/h      3.0M 7/8
  30%      151.4k/h        114.1k/h      2.7M 7/8
  50%      170.4k/h        118.5k/h      2.8M 7/8
```

Above 20% the selection window keeps improving and the next one does not. Treat
any result quoted at high participation with suspicion, including ours.

## The other lane: can position trading absorb billions?

If market making has use for 3M, the obvious question is whether holding for days
can deploy more. `ge500/flip/swing.py` tests this over the daily history with both
an instant-buy and an instant-sell price: 2025-09 to 2026-12, 1.62M bars, 4,073
items, 83% of all item-days. The database also has such bars from January 2025,
but until September only for 130 to 520 items, so they are left out. An item can
be bought once it has 60 days behind it, so trading starts in November 2025.

The decisive move is separating **directional alpha** from **execution cost** by
running each signal under three execution models: `cross` (market orders both
ways), `mid` (both legs at the midpoint), and `patient` (limit orders both ways).
Starting with 100M, on items that trade at least 50M gp on a usual day
(`flip swing --capital 100e6`):

```
    signal     exec       final     total    maxDD  trips   win
 reversion    cross       35.8M    -64.2%   -72.4%    323  0.30
 reversion      mid       69.7M    -30.3%   -45.9%    291  0.45
 reversion  patient      120.7M     20.7%   -21.6%    272  0.51
  momentum    cross        0.0M   -100.0%  -100.0%    668  0.31
  momentum      mid        0.2M    -99.8%   -99.8%    662  0.42
  momentum  patient       20.2M    -79.8%   -87.0%   1452  0.55
    spread    cross        0.0M   -100.0%  -100.0%   1047  0.08
    spread      mid       76.4M    -23.6%   -28.6%    580  0.44
    spread  patient      484.7M    384.7%    -1.3%   2112  0.86
```

Read the `mid` column. **None of the three signals predicts where a price goes**:
all of them lose money once the spread is taken out, and mean reversion, which an
earlier version of this page called the exception, loses 30% with the real tax.
What earns under `patient` is the spread, not the forecast. That makes it the
same business as market making, once a day instead of every five minutes.

### Two items that nearly fooled us

Some days are not a market. On 2026-02-23 Mint cake, normally 33 units a day at a
4% spread, traded 31,642 units between 80,828 and 231,982. An early version of
the simulation bought at the low, sold at the high the next day, and made 43% of
its whole profit there. `max_capture_vs_typical` caps the assumed spread at twice
the item's own usual one.

That was not enough. On 2026-03-21 a thousand Antifire mix(1), worth about 230 gp,
changed hands at 287,000 each. The simulation held some and sold them that day,
and that single sale was a third to half of its profit, depending on the starting
capital. An order that stands there fills at its own price, not at that one. So
now a sale gets at most twice the item's median price of the last week, a purchase
above that does not happen (`max_jump`), and one freak day no longer makes a dead
item count as busy.

### It does not scale either

```
     start       final     profit     gp/day    maxDD   top item  names
       10M        394M      +384M      0.80M    -2.0%        16%     67
      100M        485M      +385M      0.80M    -1.3%        16%     67
    1,000M      1,388M      +388M      0.81M    -1.0%        16%     68
   10,000M     10,392M      +392M      0.82M    -0.1%        16%     69
```

**About 0.8M gp a day, whether you start with 10M or with a thousand times as
much.** Per month it earned about 24M until September 2026 and 43M since. That is
when the feed began to record the trades of all clients (see
`SOURCE_SWITCH_2026-09-30.md`), and 10% of more recorded trade is more. It does not
mean the market got better.

## Two methods, one shape

| method | data | horizon | fills | result |
|---|---|---|---|---|
| market making | 5-minute bars, 168h | minutes | explicit flow model | ~2.6M gp/day around the clock |
| position trading | daily bars, 14 months | days | patient, guarded against freak days | ~0.8M gp/day |

The amounts differ by a factor of three: one re-quotes every five minutes, the
other once a day. What they agree on is the shape. Both earn the spread and not
the forecast, both live mostly off runes, essence and feathers (61% of the profit
in the daily test), and **neither earns more with more gold.** They are not fully
independent witnesses, since both take a share of the same recorded trade.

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
python -m ge500 flip validate --hours 168    walk-forward: pick on A, score on B
python -m ge500 flip swing --capital 100e6   daily position trading by execution model
```

## Honest limitations

- **The five-minute window is seven days**, split into 3.5 days of selection and
  3.5 days of scoring. In September the same measurement on two-day windows ranged
  from 30k to 80k gp/hour depending on where the window fell, so treat 107k as one
  week's result, not as a forecast.
- **No queue position.** Two flippers quoting the same price do not both fill.
  The 10% participation cap is a crude stand-in for competition, and on items with
  one coin of margin, which is most of the basket, nobody can offer a better price
  to get ahead.
- **No price impact.** Your own buying is assumed not to move the price. At 10%
  participation that is roughly defensible; at 50% it is not.
- **Two-sided daily data for nearly every item starts in September 2025.** Earlier
  years exist in
  `daily_prices_weirdgloop` but carry a single price with no instant-buy /
  instant-sell split, so a spread-paying backtest cannot honestly run on them.
- **The swing result rests on one execution assumption.** `patient` assumes
  every limit order fills within the day, up to 10% of that day's flow. The guards
  against freak days bound the damage but do not eliminate the assumption.
