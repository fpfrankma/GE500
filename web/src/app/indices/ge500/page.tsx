import type { Metadata } from "next";
import Link from "next/link";
import { LineChart, WeightBar } from "@/components/Chart";
import { ProvenanceLegend } from "@/components/Badges";
import { Panel, QuoteHeader, Stat } from "@/components/Panels";
import { fmtGp, fmtIndex, fmtPct, itemHref, toneOf } from "@/lib/format";
import { sectorSlug } from "@/lib/format";
import {
  getConstituents,
  getContributors,
  getIndexHeader,
  getIndexSeries,
  getObservedStart,
  getSectorComposition,
} from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

export const metadata: Metadata = {
  title: "GE500 index — level, constituents and weights",
  description:
    "GE500 is a traded-value-weighted index of 500 economically significant Old School RuneScape Grand Exchange items, capped at 2% per constituent and rebalanced quarterly.",
  alternates: { canonical: "/indices/ge500" },
};

export default async function Ge500Page() {
  const [header, series, observedFrom, constituents, composition, contributors] =
    await Promise.all([
      getIndexHeader("GE500"),
      getIndexSeries("GE500", "MAX"),
      getObservedStart("GE500"),
      getConstituents("GE500", 500),
      getSectorComposition("GE500"),
      getContributors("GE500", 8),
    ]);
  if (!header) return <p className="section">No published GE500 data.</p>;

  const equipmentWeight = composition
    .filter((c) => /Equipment|Accessories/.test(c.sector))
    .reduce((a, c) => a + c.weight, 0);

  return (
    <>
      <Beacon route="/indices/ge500" />
      <div className="section">
        <div className="crumb">Index</div>
        <h1 className="page-title">GE500</h1>
        <p className="lede" style={{ maxWidth: "82ch" }}>
          A traded-value-weighted index of 500 economically significant Grand Exchange
          items, capped at 2% per constituent, rebalanced quarterly. It measures the
          price level of the items that carry the most trading value — not the value of
          the OSRS economy.
        </p>
      </div>

      <div className="section panel">
        <QuoteHeader
          name="GE500"
          value={header.value}
          ret1d={header.ret1d}
          provenance={header.provenance}
          source={header.source}
          returns={[
            { label: "7D", value: header.ret7d },
            { label: "30D", value: header.ret30d },
            { label: "YTD", value: header.retYtd },
            { label: "Since 2019", value: header.retAll },
          ]}
        />
        <LineChart points={series} height={380} valueFormat={(v) => v.toFixed(0)} />
        <ProvenanceLegend
          tiers={series.map((p) => p.provenance)}
          observedFrom={observedFrom}
        />
        <div className="stat-grid">
          <Stat label="Constituents" value={header.constituents ?? "—"} />
          <Stat
            label="Effective N"
            value={header.effectiveN ? header.effectiveN.toFixed(0) : "—"}
            sub="equal-weight equivalent"
          />
          <Stat label="Largest weight" value={fmtPct(header.top1Weight, 2, false)} sub="cap 2.00%" />
          <Stat label="Top 10 weight" value={fmtPct(header.top10Weight, 1, false)} />
          <Stat label="History from" value={header.firstDate} sub="reconstructed" />
        </div>
      </div>

      <div className="section grid grid-2">
        <Panel title="Sector composition" flush>
          <div className="note" style={{ margin: 14 }}>
            <strong>Read this before the weights.</strong> Traded value on the Grand
            Exchange is heavily concentrated in durable combat equipment. Equipment and
            accessories were given {fmtPct(equipmentWeight, 1, false)} of GE500 at the last
            quarterly rebalance; prices have moved the shares a little since.
            That is a real property of the market, not an artefact of the index — but it
            does mean GE500 is dominated by gear turnover.
          </div>
          <div className="scroll-x">
            <table className="table">
              <thead>
                <tr>
                  <th>Sector</th>
                  <th>Items</th>
                  <th>Weight</th>
                  <th style={{ width: 130 }}></th>
                </tr>
              </thead>
              <tbody>
                {composition.map((c) => (
                  <tr key={c.sector}>
                    <td className="name">
                      {c.sector === "Unclassified" ? (
                        c.sector
                      ) : (
                        <Link href={`/sector/${sectorSlug(c.sector)}`}>{c.sector}</Link>
                      )}
                    </td>
                    <td className="num">{c.count}</td>
                    <td className="num">{fmtPct(c.weight, 1, false)}</td>
                    <td>
                      <WeightBar value={c.weight} max={composition[0].weight} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="Daily contribution" flush>
          <p className="small dim" style={{ padding: "12px 14px", margin: 0 }}>
            Each constituent&rsquo;s share of the index move: yesterday&rsquo;s weight
            multiplied by today&rsquo;s return.
          </p>
          <div className="scroll-x">
            <table className="table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Weight</th>
                  <th>1D</th>
                  <th>Contribution</th>
                </tr>
              </thead>
              <tbody>
                {[...contributors.top.slice(0, 5), ...contributors.bottom.slice(0, 5)].map(
                  (c) => (
                    <tr key={c.itemId}>
                      <td className="name">
                        <Link href={itemHref(c.itemId, c.slug)}>{c.name}</Link>
                      </td>
                      <td className="num">{fmtPct(c.weight, 2, false)}</td>
                      <td className={`num ${toneOf(c.ret1d)}`}>{fmtPct(c.ret1d)}</td>
                      <td className={`num ${toneOf(c.contribution)}`}>
                        {fmtPct(c.contribution, 3)}
                      </td>
                    </tr>
                  )
                )}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <div className="section">
        <Panel
          title={`Constituents (${constituents.length})`}
          flush
          action={<span className="tiny faint">Latest quarterly rebalance</span>}
        >
          <div className="scroll-x">
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Item</th>
                  <th>Sector</th>
                  <th>Weight</th>
                  <th>Price</th>
                  <th>1D</th>
                  <th>Traded value</th>
                </tr>
              </thead>
              <tbody>
                {constituents.map((c) => (
                  <tr key={c.itemId}>
                    <td className="num faint">{c.rank}</td>
                    <td className="name">
                      <Link href={itemHref(c.itemId, c.slug)}>{c.name}</Link>
                    </td>
                    <td className="small dim">{c.sector ?? "—"}</td>
                    <td className="num">
                      {fmtPct(c.weight, 2, false)}
                      {c.capped && (
                        <span className="faint tiny" title="Weight limited by the 2% cap">
                          {" "}
                          cap
                        </span>
                      )}
                    </td>
                    <td className="num">{c.price === null ? "—" : fmtIndex(c.price)}</td>
                    <td className={`num ${toneOf(c.ret1d)}`}>{fmtPct(c.ret1d)}</td>
                    <td className="num">{fmtGp(c.tradedValue)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <div className="section">
        <Panel title="Methodology summary">
          <div className="grid grid-2">
            <div className="small dim">
              <p style={{ marginTop: 0 }}>
                <strong className="dim">Selection.</strong> Eligible items are ranked by
                median daily traded value over the trailing 90 days ending the day before
                a rebalance. The top 500 form the index, with a 20% rank buffer to limit
                churn.
              </p>
              <p>
                <strong className="dim">Weighting.</strong> Proportional to median daily
                traded value, capped at 2%, with the excess redistributed proportionally.
              </p>
              <p>
                <strong className="dim">Eligibility.</strong> At least 60 days of history,
                priced on at least 70% of window days, at least 10M gp/day median traded
                value, and a trailing daily-return standard deviation of no more than 15%.
              </p>
            </div>
            <div className="small dim">
              <p style={{ marginTop: 0 }}>
                <strong className="dim">Continuity.</strong> Each rebalance chains off the
                previous index level, so changing constituents can never by itself move
                the index.
              </p>
              <p>
                <strong className="dim">Extreme prices.</strong> For valuation only, a
                constituent&rsquo;s price moves toward the market with a ±50% daily speed
                limit. Displayed item prices are never modified.
              </p>
              <p>
                <strong className="dim">Exclusions.</strong> Armour-set bundles (which
                trade alongside their own components) and Old School Bond (a monetary
                instrument) are excluded.
              </p>
              <p>
                <Link href="/methodology">Full methodology →</Link>
              </p>
            </div>
          </div>
        </Panel>
      </div>
    </>
  );
}
