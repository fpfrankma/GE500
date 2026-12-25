# GE500

GE500 is a market-data platform for the Grand Exchange, the player-driven
marketplace of Old School RuneScape (OSRS). It collects trade data every hour,
stores it in PostgreSQL with row-level provenance, builds a 500-item
traded-value-weighted index and 13 sector indices on a point-in-time engine,
runs adversarial research on seven years of history, and publishes read models
to a Next.js site.

The engineering is what a production data pipeline needs: idempotent ingestion,
self-healing collection, explicit lineage, no-lookahead backtests enforced by
tests, and a hard line between the code that computes numbers and the code that
displays them.

Unofficial fan project. Not affiliated with or endorsed by Jagex Ltd.

![GE500 home: the index since 2019, market internals and the deterministic daily summary](docs/screenshots/home.png)

| Markets: breadth and the day's movers | The Old School Bond, the economy's monetary benchmark |
|---|---|
| ![Markets page](docs/screenshots/markets.png) | ![Bond page](docs/screenshots/bond.png) |

<sub>Screenshots of the site running locally against the live database, data as of 2026-11-29.</sub>

## Architecture

```mermaid
flowchart LR
    API["OSRS Wiki Real-time Prices API<br/>/mapping /5m /1h /24h /latest /timeseries"]
    WG["Weirdgloop exchange history<br/>official guide prices since 2015"]
    C["Collector<br/>run collect: hourly, idempotent,<br/>heals 72h hourly / 7d daily gaps"]
    B["Backfill jobs<br/>/timeseries and Weirdgloop"]
    PG[("PostgreSQL<br/>observation tables with a provenance column:<br/>observed / source_historical / derived / backcast<br/>+ raw_payloads + pipeline_runs")]
    A["Analytics<br/>daily_price_stats, sectors,<br/>point-in-time index engine, anomaly policy"]
    R["Research desk<br/>finders, due-diligence checks,<br/>event studies, packets"]
    P["Publish<br/>read models; index levels tagged<br/>OBSERVED / RECONSTRUCTED / BACKCAST"]
    W["Next.js site<br/>reads only, apart from its page counter;<br/>server-rendered SVG charts"]
    API --> C --> PG
    API --> B
    WG --> B --> PG
    PG --> A
    A --> R
    A --> P --> W
```

| Layer | Where | What it guarantees |
|---|---|---|
| Collection | `ge500/api`, `ge500/ingest`, `ge500/jobs.py` | Contact-bearing User-Agent (refuses to run without one), explicit interval timestamps, retry with backoff, 1 request/s pacing, a lockfile against overlapping runs. Re-ingesting an interval inserts nothing (`(item_id, interval_start)` keys). Unknown item ids become stub items instead of dropped rows. |
| Storage | `sql/001`–`007` | Every row of the interval tables carries `provenance`; latest snapshots are always observed and Weirdgloop has a table of its own. Raw responses of the interval and mapping calls are archived gzipped, those of `/latest` and the long backfills are not. Every run is recorded in `pipeline_runs`, crashes included. |
| Analytics | `ge500/analytics` | Deterministic, rebuildable `daily_price_stats` (trailing windows only). The index engine selects at T from data dated T−1 or earlier. |
| Research | `ge500/research` | Findings come from deterministic code; a story's prose may only quote percentages present in its evidence (a regression test checks this on published data). |
| Publish | `ge500/publish` | Index math runs once, in Python; the site reads finished tables and cannot drift from the methodology. |
| Site | `web/` | Next.js 15 + TypeScript, server-rendered SVG charts with no chart library, a cookie-free page counter that stores only (date, route, count). |

## The index

GE500 holds the top 500 items by median daily traded value over a trailing
90-day window, weighted by that traded value and capped at 2% per item. It
rebalances quarterly with a 20% rank buffer. Eligibility requires 60 days of
history, prices on at least 70% of window days, at least 10M gp/day median
traded value, and daily-return volatility of at most 15%. The level chains
through a divisor, so constituent changes never jump the index. GE500 Equal
Weight holds the same constituents equally weighted. Each sector index holds
every eligible item in its sector, with the cap raised to the tightest feasible
level where a sector has too few items for 2%. Full methodology:
[`docs/GE500_METHODOLOGY_DRAFT.md`](docs/GE500_METHODOLOGY_DRAFT.md).

## Findings

From one research run over 2019-03-31 to 2026-09-07 (reconstructed history plus
the first collected days). The tools behind it are `python -m ge500 research scan`,
`research packet --story <slug>`, `research verify` and `source report`. They always
use everything published so far, so today they give newer figures than these:

| Finding | Numbers |
|---|---|
| Supplies inflated, gear did not | An unweighted average of the five supply sector indices rose **+71.3%**; the four equipment sectors rose **+3.7%**, a **67.6-point** gap. |
| Weighting decides the answer | Over the same window GE500 returned **−28.7%** and GE500 Equal Weight **+33.8%**: identical constituents, opposite signs. |
| Gold lost ground against the Bond | The Old School Bond went from 3,709,428 gp to 11,273,388 gp (**+203.9%**). Deflated by the Bond, GE500 fell **−76.3%**, and none of the 15 published indices kept pace. |
| An obvious explanation, refuted | The Bond fell **22.5%** in the 30 days after the December 2021 Grand Exchange tax, but **27.4%** over the same calendar window in 2020, with no tax. The tax month sits at the 0.8th percentile of all 30-day windows and only the 10.5th of December–January windows. Verdict: **REJECTED**; the pattern is seasonal. |
| The record week, in context | The largest weekly move is **−13.84%** (2022-01-04 to 01-11, z = −6.80), the week the Nex boss and its gear released. 80% of the 403 items of the 2026 basket that already traded then fell, so the decline was broad, but the index had risen 21.0% and 14.1% in the two prior months, so it is reported as the reversal of a rally, not a crash. |
| The feed changed population | On 2026-09-30 the source moved from RuneLite-client trades to Jagex data for all clients. Prices stayed continuous (median 2-day return across the switch −0.04%, 52nd percentile of the prior 90 days); volumes did not: the median item's volume ratio was **1.38x**, with p10–p90 of 1.03–2.26x across 4,037 items. |

## How it avoids fooling itself

**Provenance tiers.** Rows enter as `observed` (fetched by the collector from
the live interval endpoints, heal windows included) or `source_historical`
(bulk backfill). Backfills use `ON CONFLICT DO NOTHING`, so they never overwrite
an observation. The one permitted change to an observed row is precision
refinement: API v1 rounded averages to whole gp, and `source refine` replaces a
v1 row with its v2 value only when volumes are identical and every price is
within 0.5 gp; the row is stamped `refined_at`. Index levels and macro series carry a tier:
OBSERVED (a collector day with no backfilled rows), RECONSTRUCTED (a source's
own history run through the full methodology), or BACKCAST (2015–2018, when
Weirdgloop reports volume on 0% of rows in 2015–2017 and 14% in 2018, so
traded-value weighting is impossible). The backcast is a separate index code and
is never chained onto GE500.

**No lookahead.** A rebalance effective on day T ranks, screens and weights
using data dated T−1 or earlier, and prices the new basket at T−1. Rolling
statistics are trailing only. The test suite enforces this by truncation
equivalence: the index computed on data up to T must equal the full-sample index
cut at T, including for the published configuration across the 2026-09-30
source switch. A control policy that peeks one day ahead fails the same test.

**Source-switch handling.** Price-derived quantities (returns, levels,
volatility) may span the switch. Volume-derived ones (ranking, weights,
liquidity tiers, the "unusual volume" screen, activity totals, flip fill
capacity) are computed from one source panel only, and the changeover day feeds
neither. `python -m ge500 health` warns when same-panel volume leaves its normal
range, which is how an unannounced change would surface. Evidence and rules:
[`docs/SOURCE_SWITCH_2026-09-30.md`](docs/SOURCE_SWITCH_2026-09-30.md).

**Anomaly policy.** The OSRS tail contains manipulated and thin prints. A hard
±50% winsorization was rejected: it admitted only 78% of genuine repricing by
day three and still let through 70% of the peak of bad prints. The index values
constituents with a circuit breaker instead,
`Pv[t] = Pv[t−1] · (1 + clip(P[t]/Pv[t−1] − 1, ±50%))`, which had admitted all of
the typical (median) genuine repricing by day three and uses no future information. It is a speed
limit, not a spike filter; bad prints are kept out by the eligibility volatility
screen. Across the six candidate policies the index's final level differed by
less than 0.2%. With the 2% cap the largest weight averaged 2.3% (weights drift
between quarterly rebalances) and the effective number of constituents ≈ 98;
uncapped, the top item averaged 10.9% and the effective number ≈ 38.

**Research guardrails.** Nine due-diligence checks are written to break claims
and return SUPPORTED, WEAKENED or REJECTED; the Bond-tax hypothesis above was
rejected outright. Every verdict follows from the numbers. A video script lists the
facts its fixed sentences rest on, and isn't written when the data stops showing
one of them. Causal language is capped at "association measured, not proof", and
update dates are context rather than evidence. The two price sources are never
silently merged: the same methodology run on each correlates 0.776 in daily
returns over 286 overlapping days, so they are chained once, at a documented
junction.

## Quick start

Requirements: Python 3.13+, PostgreSQL 17 (Docker or native), Node 22+ for the
site.

```bash
cp .env.example .env          # set POSTGRES_PASSWORD (and in the URLs) and GE500_CONTACT
docker compose up -d          # PostgreSQL 17 with the ge500 and ge500_test databases

python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m ge500 db init       # apply sql/ migrations
python -m ge500 run collect   # first run fills the heal windows: about 370 requests at 1/s
python -m ge500 health        # exit 1 when unhealthy
```

History, analytics and the site:

```bash
python -m ge500 backfill timeseries   # one paced request per item (~1 year of daily history)
python -m ge500 backfill weirdgloop   # guide prices since 2015, one paced request per item
python -m ge500 analytics derive      # rebuild daily_price_stats
python -m ge500 sectors classify      # 13-sector taxonomy + structural exclusions
python -m ge500 publish run           # indices, constituents, breadth, snapshots, report

cd web && npm ci && cp .env.local.example .env.local   # then put your database password in .env.local
npm run dev
```

`python -m ge500 --help` lists every command, including `source report`
(measures the 2026-09-30 switch), `methodology run`, `research scan|packet|verify`
and the flipping study (`flip`; see [`docs/FLIPPING.md`](docs/FLIPPING.md)).

### Scheduling

Collection is one idempotent command; run it at 7 minutes past every hour.

- **cron (Linux/macOS):** [`scripts/crontab.example`](scripts/crontab.example)
  runs `run collect` hourly and `analytics derive` + `publish run` daily at
  02:35 UTC, after the previous day's window is collected.
- **No scheduler:** [`scripts/collect_loop.sh`](scripts/collect_loop.sh) runs the
  collector now and then at every hh:07 UTC.
- **Windows:** [`scripts/register_tasks.ps1`](scripts/register_tasks.ps1)
  registers user-level scheduled tasks for the same two jobs.

Missed runs cost nothing inside the heal windows (24 hours for five-minute bars,
72 hours hourly, 7 days daily). After a longer break, `backfill fivemin` and
`backfill timeseries` load what is missing. When `GE500_PG_BIN` and `GE500_PG_DATA` are set, `run collect` starts a
local PostgreSQL that is down.

## Tests and CI

```bash
python -m pytest -q          # offline tests; DB tests run when GE500_TEST_DATABASE_URL is set
python -m pytest -m live     # opt-in: three small contract checks against the live API
cd web && npm run typecheck && npm test
```

DB tests rebuild the schema of a database whose name must end in `_test`, and
skip when none is configured. They cover idempotent re-ingestion, stub items,
rollback on mid-ingest failure, backfill never overwriting observations,
precision refinement, health checks and the provenance of published series.
Offline tests cover the index engine (lookahead, caps, divisor continuity,
buffers), anomaly policies, source panels, sectors, the flipping engine and the
research safeguards.

Two suites need a database filled from real history and skip otherwise: the
research regression tests (`GE500_RESEARCH_DATABASE_URL`) and the site's query
tests (`GE500_DATABASE_URL` in `web/.env.local`).

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs a syntax check and
the pytest suite on Python 3.13 and 3.14 against a PostgreSQL 17 service, and
the web typecheck and vitest suite on Node 22.

## Data sources and terms

| Source | Used for | Terms |
|---|---|---|
| [OSRS Wiki Real-time Prices API](https://oldschool.runescape.wiki/w/RuneScape:Real-time_Prices) (`prices.runescape.wiki`) | All collected observations | Offered for community projects and tools; the one request is a descriptive User-Agent, which the collector enforces via `GE500_CONTACT`. |
| [Weirdgloop API](https://runescape.wiki/w/RuneScape:Grand_Exchange_Market_Watch/Usage_and_APIs) (`api.weirdgloop.org`) | Daily guide-price history since 2015 | Asks for a descriptive User-Agent; requests are paced at 1/s. |
| [OSRS Wiki](https://oldschool.runescape.wiki/w/Game_updates) | Optional update calendar for research context | Text licensed CC BY-NC-SA 3.0. Not shipped; see [`data/README.md`](data/README.md). |

This repository ships code only. It contains no collected market data, and the
test fixtures are synthetic. RuneScape and Old School RuneScape are trademarks
of Jagex Ltd.

## Known limits

- **Survivorship.** History is backfilled for items in today's mapping, so items
  delisted before collection began are absent from the reconstructed period.
- **Reconstructed history is a backtest.** The methodology was designed in 2026
  and applied to 2019–2026 data. It uses no future data, but its design choices
  (cap, size, screens) were made with the whole period in view. So was the choice
  of sectors to publish, which follows how many items they have in late 2025.
- **Two estimators.** The Weirdgloop period uses a single daily guide price; the
  wiki period uses side averages of instant-buy and instant-sell trades.
- **Before 2026-09-30 the feed is a sample.** RuneLite-panel volumes describe
  RuneLite users' trading, not the whole market.
- **Republishing rewrites history.** `publish run` rebuilds every published
  value; earlier publications are not versioned.
- **CI runs on an empty database.** The end-to-end publish path and the
  data-dependent research and site tests run only against a populated database.
  `next build` prerenders pages from the published tables, so it needs one too.
- **Next.js 15 bundles a PostCSS version with open advisories** that are fixed
  only in Next 16; PostCSS runs at build time only.

## License

Code: MIT. See [LICENSE](LICENSE). The repository ships no market data. The optional update calendar is built by each operator from the OSRS Wiki, whose text is CC BY-NC-SA 3.0, and is not covered by this license.
