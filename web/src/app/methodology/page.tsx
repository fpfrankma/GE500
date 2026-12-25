import type { Metadata } from "next";
import Link from "next/link";
import { ProvenanceBadge } from "@/components/Badges";
import { Panel } from "@/components/Panels";
import { getCollectorStatus, getIndexHeader } from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 900;

export const metadata: Metadata = {
  title: "Methodology and data provenance",
  description:
    "How GE500 is built: eligible universe, exclusions, representative price, selection, weighting, caps, rebalancing, extreme-price treatment, and exactly which parts of the history are observed, reconstructed or backcast.",
  alternates: { canonical: "/methodology" },
};

export default async function MethodologyPage() {
  const [ge, status] = await Promise.all([
    getIndexHeader("GE500"),
    getCollectorStatus(),
  ]);

  return (
    <>
      <Beacon route="/methodology" />
      <div className="section">
        <div className="crumb">Reference</div>
        <h1 className="page-title">Methodology</h1>
        <p className="lede" style={{ maxWidth: "82ch" }}>
          GE500 is designed so that someone who works with equity indices recognises the
          construction, and so that any published number can be traced back to the data
          that produced it. This page is the plain-English version; the limitations
          section is not buried.
        </p>
      </div>

      <div className="section grid grid-2">
        <Panel title="In one paragraph">
          <p className="small dim" style={{ marginTop: 0 }}>
            Every day, each tradeable item gets one representative price and one traded
            value. Four times a year we rank items by how much trading value flows
            through them, take the top 500 that pass a set of quality screens, and give
            each a weight proportional to its traded value — capped at 2% so no single
            item dominates. Between rebalances the basket is held fixed and the index
            simply follows its prices. The level starts at 1000 and every rebalance
            chains off the previous level, so changing constituents can never by itself
            move the index.
          </p>
        </Panel>
        <Panel title="What GE500 is not">
          <p className="small dim" style={{ marginTop: 0 }}>
            It is not &ldquo;the value of the OSRS economy&rdquo;. It is a price index of
            the 500 items with the most trading value, and trading value in this market
            is heavily concentrated in durable combat equipment. It does not measure the
            money supply, the cost of playing, or total player wealth. For the broader
            picture, read it next to{" "}
            <Link href="/indices/ge500-equal">GE500 Equal Weight</Link> and{" "}
            <Link href="/markets">market breadth</Link>, which routinely disagree with it.
          </p>
        </Panel>
      </div>

      <div className="section prose">
        <h2 id="universe">Eligible universe</h2>
        <p>
          The universe is every item tradeable on the Grand Exchange, taken from the OSRS
          Wiki real-time prices item mapping. An item can enter once it has enough
          price history, and drops out at the next rebalance when it no longer trades
          enough.
        </p>

        <h3 id="exclusions">Structural exclusions</h3>
        <p>
          Three groups are removed before any liquidity test, because including them would
          make the index measure the wrong thing at any level of liquidity.
        </p>
        <table>
          <thead>
            <tr>
              <th>Excluded</th>
              <th>Why</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Armour and robe &ldquo;set&rdquo; items</td>
              <td>
                A set placeholder trades on the Grand Exchange alongside the individual
                pieces it contains. Counting both counts the same goods twice. Measured on
                live data, set items carry roughly 6% of the traded value of the top 750
                items — large enough to distort sector weights. The components stay; the
                wrapper goes.
              </td>
            </tr>
            <tr>
              <td>Old School Bond</td>
              <td>
                It is redeemable for membership, which makes it a monetary instrument
                rather than a good. An index of goods prices should not contain the
                instrument used to price them. It is published separately on the{" "}
                <Link href="/macro/bond">Bond page</Link>.
              </td>
            </tr>
            <tr>
              <td>Noted duplicates</td>
              <td>A second listing of an item already in the universe.</td>
            </tr>
          </tbody>
        </table>

        <h3 id="eligibility">Eligibility screens</h3>
        <p>
          Assessed at each rebalance over the trailing 90 days ending the day{" "}
          <em>before</em> the rebalance takes effect:
        </p>
        <ul>
          <li>At least 60 days of price history — excludes launch-period price discovery.</li>
          <li>Priced on at least 70% of days in the window — excludes items that do not trade continuously.</li>
          <li>At least 10 million gp per day of median traded value — a safety net rather than the real selector; the 500th-ranked item typically trades hundreds of millions of gp per day.</li>
          <li>
            Trailing daily-return standard deviation no greater than 15% — excludes items
            whose price series is dominated by thin or manipulated prints. This screen
            does most of the work of keeping the index clean.
          </li>
          <li>A price within the last seven days.</li>
        </ul>

        <h2 id="price">Representative price</h2>
        <p>
          The source reports two averages per item per day: the average price of
          instant-buy transactions and the average price of instant-sell transactions.
          The index uses a <strong>blended daily price</strong> — the volume-weighted
          blend of the two:
        </p>
        <p>
          <code>P = (avg_high × vol_high + avg_low × vol_low) ÷ (vol_high + vol_low)</code>
        </p>
        <p>
          When only one side traded, that side is used. When both volumes are zero, the
          plain mean of the available averages is used.
        </p>
        <p>
          This is deliberately <strong>not</strong> called a VWAP. It would only equal a
          true volume-weighted average price if the source&rsquo;s own side averages were
          themselves unit-weighted across every trade, and the source does not guarantee
          that. For the same reason, the instant-buy and instant-sell figures are never
          described as a bid and an ask: they are trade averages, and no order book is
          published.
        </p>

        <h2 id="weighting">Selection and weighting</h2>
        <p>
          Eligible items are ranked by <strong>median</strong> daily traded value over the
          selection window — median rather than mean, so a single enormous day cannot buy
          an item a place in the index. The top 500 are selected, with a 20% rank buffer:
          an existing constituent is kept while it ranks inside 600, and a new item enters
          when it ranks inside 400 and a seat is free. Seats still empty after that go to
          the best-ranked items left. This limits membership churn from rank noise.
        </p>
        <p>
          Weights are proportional to median daily traded value, then capped at{" "}
          <strong>2%</strong>, with the excess redistributed proportionally among uncapped
          constituents until no weight exceeds the cap.
        </p>
        <p>
          Traded-value weighting is used because RuneScape items have no share count or
          float, so no true market capitalisation exists. Traded value is the honest
          analogue: it measures economic significance, and moving an item&rsquo;s weight
          requires moving real volume, which is expensive. The 2% cap was chosen as the
          loosest cap that keeps the maximum single-item daily index impact at a rebalance at
          or below 1% (2% times the 50% daily speed limit; a weight that has drifted above
          2% since can move it a little more), while still leaving roughly three-quarters of index weight determined by
          traded value rather than by the cap itself.
        </p>

        <h2 id="rebalancing">Rebalancing</h2>
        <ul>
          <li>Quarterly, effective at the start of the period.</li>
          <li>Selection and weighting use only data dated on or before the day prior to the effective date.</li>
          <li>Weights reset to their capped targets at each rebalance and drift freely in between.</li>
          <li>A newly released item is ineligible until it satisfies the history and coverage tests, with no exception for size.</li>
          <li>An item that stops trading is held at its last price to the end of the period, then dropped; the chaining absorbs the removal.</li>
        </ul>

        <h2 id="extreme">Extreme and missing prices</h2>
        <div className="note">
          <strong>Displayed prices are never modified.</strong> The rules below decide
          only what price the <em>index</em> uses to value a constituent. Every item page
          shows the unmodified market price.
        </div>
        <p>
          Parts of the item universe print moves of several thousand percent on
          apparently real volume. Left untreated these dominate any broad index. The
          index therefore moves a constituent&rsquo;s valuation price toward the market
          price with a <strong>±50% daily speed limit</strong>:
        </p>
        <p>
          <code>Pv(t) = Pv(t−1) × (1 + clip(P(t) ÷ Pv(t−1) − 1, −50%, +50%))</code>
        </p>
        <p>
          A genuine repricing larger than the limit is admitted in full over consecutive
          days rather than being permanently suppressed; a spike that reverts is never
          fully admitted and unwinds on its own; and no single constituent can move the
          index by more than its weight times the limit on any day. It uses no future
          information: nothing that happens later changes the value of a day.
        </p>
        <p>
          A simple hard cap on daily returns was tested and rejected: measured on real
          data it admitted only about three-quarters of genuine repricing while still
          letting through most bad prints, and permanently decoupled the valuation series
          from the market for a large share of the item universe.
        </p>

        <h2 id="sectors">Sectors</h2>
        <p>
          Every index-eligible item has exactly one primary sector, assigned by primary
          economic use. Combat equipment is split by the style a piece is built for rather
          than kept as a single sector, because a single combat sector would carry the
          large majority of traded value — making the sector and the index the same series
          and destroying any sector-rotation signal.
        </p>
        <p>
          Classification is produced by an ordered rule set over item names, overridden by
          explicit human review, which also reads the in-game examine text, for the items
          that carry index weight. Each label records how it was produced and whether a human confirmed it.
          Items whose examine text does not genuinely establish an economic role are
          recorded as ambiguous rather than assigned a sector by guesswork.
        </p>

        <h2 id="provenance">Data provenance</h2>
        <p>
          Not all history is equal, and the site never pretends otherwise. Every index
          level carries one of three tiers, shown on charts by colour and on the level by a
          badge. Item prices and market breadth carry none: they are from the newest
          collected day, and an item&rsquo;s chart also contains the source&rsquo;s own
          history from before the collector started.
        </p>
        <table>
          <thead>
            <tr>
              <th>Tier</th>
              <th>Meaning</th>
              <th>Period</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>
                <ProvenanceBadge tier="OBSERVED" />
              </td>
              <td>
                Computed from market data this project&rsquo;s own collector fetched from
                the live feed, which it polls every hour. A day that contains any
                backfilled row is not observed.
              </td>
              <td>September 2026 onward</td>
            </tr>
            <tr>
              <td>
                <ProvenanceBadge tier="RECONSTRUCTED" />
              </td>
              <td>
                Computed from a source&rsquo;s own contemporaneous history using the full
                methodology, including traded-value weights.
              </td>
              <td>{ge?.firstDate ?? "2019"} to August 2026</td>
            </tr>
            <tr>
              <td>
                <ProvenanceBadge tier="BACKCAST" />
              </td>
              <td>
                The full methodology is <em>not</em> reconstructible, because trading
                volume was not recorded. A substitute rule was used. Never chained onto
                GE500.
              </td>
              <td>2015–2018, equal weight only</td>
            </tr>
          </tbody>
        </table>
        <p>
          The boundary at the start of 2019 is not a preference. Volume coverage in the
          historical source is 0% for 2015–2017 and about 14% for 2018. From 2019 on it
          is 98–100%, except in 2021, when it is 90%. Traded value cannot be computed without volume, and no volume
          figure is ever imputed to extend the series. That is why the 2015–2018
          equal-weight series is published as a separate index on the equal-weight page
          rather than spliced onto GE500.
        </p>

        <h2 id="limitations">Known limitations</h2>
        <ol>
          <li>
            <strong>Survivorship bias in all pre-collector history.</strong> Historical
            prices can only be requested for items in <em>today&rsquo;s</em> mapping. Any
            item that was tradeable historically and is not tradeable now is missing
            entirely. The size of that gap cannot be measured from our data. About a
            quarter of today&rsquo;s universe did not exist in 2019. This is why no
            pre-collector value is called an observation.
          </li>
          <li>
            <strong>Reconstructed traded value uses a different estimator.</strong> The
            historical source provides one guide price and a volume per day, so traded
            value there is price × volume — not the same construction as the observed
            figure.
          </li>
          <li>
            <strong>Source agreement depends on liquidity.</strong> Across overlapping
            days the two historical sources differ by well under 1% at the median for the
            most liquid items, but by tens of percent for the thinly traded tail, and they
            disagree most on large-move days.
          </li>
          <li>
            <strong>The live feed changed source on 30 September 2026.</strong> It moved
            from trades seen by RuneLite clients to Jagex data covering every game client.
            Prices carry straight across the change. Volumes do not: they rose by about
            1.4× for the typical item and roughly 3× for bot-farmed goods, so volume and
            traded value from before and after are never mixed in one ranking, average or
            comparison. Each rebalance ranks on one source&rsquo;s days only.
          </li>
          <li>
            <strong>GE500 is turnover-weighted, not wealth-weighted.</strong> With no
            circulating-supply data, traded value is the only available analogue to market
            capitalisation — but it weights by churn. Items that change hands often count
            more than items that are widely held and rarely sold.
          </li>
          <li>
            <strong>Sector labels for some recently released items are provisional</strong>,
            where the examine text does not clearly establish an economic role.
          </li>
          <li>
            <strong>Seasoning is 60 days</strong>, shorter than ideal for a game with
            frequent content releases; a longer rule cannot yet be validated against
            enough history.
          </li>
        </ol>

        <h2 id="versions">Version history</h2>
        <table>
          <thead>
            <tr>
              <th>Version</th>
              <th>Date</th>
              <th>Change</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>0.1-draft</td>
              <td>September 2026</td>
              <td>
                Initial provisional methodology: 500 constituents, traded-value weights
                capped at 2%, quarterly rebalance with a 20% buffer, circuit-breaker
                valuation treatment, bundle and Bond exclusions, 13-sector taxonomy.
              </td>
            </tr>
            <tr>
              <td>0.2-draft</td>
              <td>25 December 2026</td>
              <td>
                Items whose price is still catching up on a jump wait for the next
                rebalance. Days without a reported volume count as unknown in the
                reconstructed history. The weight cap of a sector follows the number of
                its members at each rebalance.
              </td>
            </tr>
          </tbody>
        </table>
        <p className="small faint">
          Any change to how index values are computed requires a version increment and a
          dated note here. Every publication rebuilds all series from the collected data.
          The same data and the same version give the same values, but a gap that is filled
          later, or a new version, can change past days, and earlier publications are not
          kept. Baskets with their weights are stored for the period of the wiki history.
        </p>
      </div>

      <div className="section">
        <Panel title="Collector status">
          <div className="row wrap small dim">
            <span>
              Last hourly observation:{" "}
              <span className="mono">
                {status.lastHour
                  ? new Date(status.lastHour).toISOString().slice(0, 16).replace("T", " ") + "Z"
                  : "—"}
              </span>
            </span>
            <span>
              Items tracked: <span className="mono">{status.items?.toLocaleString()}</span>
            </span>
            <span>
              Index data through: <span className="mono">{ge?.date ?? "—"}</span>
            </span>
          </div>
        </Panel>
      </div>
    </>
  );
}
