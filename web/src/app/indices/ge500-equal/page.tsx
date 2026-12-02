import type { Metadata } from "next";
import Link from "next/link";
import { LineChart, MultiLineChart } from "@/components/Chart";
import { ProvenanceBadge, ProvenanceLegend } from "@/components/Badges";
import { Panel, QuoteHeader, Stat } from "@/components/Panels";
import { fmtIndex, fmtPct, toneOf } from "@/lib/format";
import {
  getBreadth,
  getIndexHeader,
  getIndexSeries,
  getObservedStart,
} from "@/lib/queries";
import type { SeriesPoint } from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

export const metadata: Metadata = {
  title: "GE500 Equal Weight — the typical constituent",
  description:
    "GE500 Equal Weight holds the same 500 constituents as GE500 but gives each an identical weight, tracking the typical item rather than where trading value is concentrated.",
  alternates: { canonical: "/indices/ge500-equal" },
};

/** Rebase two series to 100 at their first common date so the comparison chart
 *  answers "which grew faster" rather than "which starts higher". */
function rebasePair(a: SeriesPoint[], b: SeriesPoint[]) {
  const bByDate = new Map(b.map((p) => [p.date, p.value]));
  const common = a.filter((p) => bByDate.has(p.date));
  if (common.length === 0) return { a: [], b: [] };
  const a0 = common[0].value;
  const b0 = bByDate.get(common[0].date) as number;
  return {
    a: common.map((p: SeriesPoint) => ({ ...p, value: (p.value / a0) * 100 })),
    b: common.map((p: SeriesPoint) => ({
      ...p,
      value: ((bByDate.get(p.date) as number) / b0) * 100,
    })),
  };
}

export default async function EqualWeightPage() {
  const [ew, ge, ewSeries, ewObservedFrom, geSeries, bcHeader, bcSeries, breadth] =
    await Promise.all([
      getIndexHeader("GE500EW"),
      getIndexHeader("GE500"),
      getIndexSeries("GE500EW", "MAX"),
      getObservedStart("GE500EW"),
      getIndexSeries("GE500", "MAX"),
      getIndexHeader("GE500EWBC"),
      getIndexSeries("GE500EWBC", "MAX"),
      getBreadth("MARKET", 5),
    ]);
  if (!ew || !ge) return <p className="section">No published data.</p>;

  const { a: ewR, b: geR } = rebasePair(ewSeries, geSeries);
  const spreadAll =
    ew.retAll !== null && ge.retAll !== null ? ew.retAll - ge.retAll : null;
  const latestBreadth = breadth.at(-1);

  return (
    <>
      <Beacon route="/indices/ge500-equal" />
      <div className="section">
        <div className="crumb">Index</div>
        <h1 className="page-title">GE500 Equal Weight</h1>
        <p className="lede" style={{ maxWidth: "82ch" }}>
          The same 500 constituents as GE500, each given an identical weight. GE500
          tells you where trading value went. This tells you what happened to the
          typical constituent. They routinely disagree, and the disagreement is the
          most informative thing on this site.
        </p>
      </div>

      <div className="section panel">
        <QuoteHeader
          name="GE500 EQUAL WEIGHT"
          value={ew.value}
          ret1d={ew.ret1d}
          provenance={ew.provenance}
          source={ew.source}
          returns={[
            { label: "7D", value: ew.ret7d },
            { label: "30D", value: ew.ret30d },
            { label: "YTD", value: ew.retYtd },
            { label: "Since 2019", value: ew.retAll },
          ]}
        />
        <LineChart points={ewSeries} height={330} valueFormat={(v) => v.toFixed(0)} />
        <ProvenanceLegend
          tiers={ewSeries.map((p) => p.provenance)}
          observedFrom={ewObservedFrom}
        />
      </div>

      <div className="section panel">
        <div className="panel-head">
          <h2 className="panel-title">Equal weight vs GE500 — both rebased to 100</h2>
          <span className="tiny faint">
            {ewR.length > 0 ? `from ${ewR[0].date}` : ""}
          </span>
        </div>
        <MultiLineChart
          height={300}
          valueFormat={(v) => v.toFixed(0)}
          series={[
            { label: "GE500", colour: "var(--recon)", points: geR },
            { label: "GE500 Equal Weight", colour: "var(--accent)", points: ewR },
          ]}
        />
        <div className="legend">
          <span className="legend-item">
            <span className="legend-swatch" style={{ background: "var(--recon)" }} />
            GE500 (traded-value weighted)
          </span>
          <span className="legend-item">
            <span className="legend-swatch" style={{ background: "var(--accent)" }} />
            GE500 Equal Weight
          </span>
        </div>
        <div className="stat-grid">
          <Stat
            label="GE500 since 2019"
            value={fmtPct(ge.retAll)}
            tone={toneOf(ge.retAll)}
          />
          <Stat
            label="Equal weight since 2019"
            value={fmtPct(ew.retAll)}
            tone={toneOf(ew.retAll)}
          />
          <Stat
            label="Spread"
            value={fmtPct(spreadAll)}
            tone={toneOf(spreadAll)}
            sub="equal weight minus GE500"
          />
          <Stat
            label="Advancing today"
            value={
              latestBreadth?.pctUp != null
                ? `${(latestBreadth.pctUp * 100).toFixed(0)}%`
                : "—"
            }
            sub="market breadth"
          />
        </div>
      </div>

      <div className="section grid grid-2">
        <Panel title="Why are these different?">
          <div className="small dim">
            <p style={{ marginTop: 0 }}>
              Both indices hold the same items. The only difference is how much each item
              counts.
            </p>
            <p>
              <strong className="dim">GE500</strong> weights by median daily traded value,
              so an item through which billions of gp flow each day moves the index far
              more than one that trades a few million. It answers:{" "}
              <em>what happened to the prices where the money actually is?</em>
            </p>
            <p>
              <strong className="dim">GE500 Equal Weight</strong> gives every constituent
              a 0.2% weight. It answers: <em>what happened to the typical item?</em>
            </p>
            <p>
              Measured over the reconstructed history, the two have a daily-return
              correlation of about 0.75 — high enough that they usually move together,
              low enough that they can tell genuinely different stories over months.
              Traded value in this market concentrates in durable combat equipment,
              which behaves very differently from consumables and raw materials.
            </p>
            <p>
              <strong className="dim">Neither is the correct one.</strong> They measure
              different things, and a claim about &ldquo;the OSRS economy&rdquo; that
              only cites one of them is incomplete.
            </p>
          </div>
        </Panel>

        <Panel title="Equal weight backcast, 2015–2018">
          {bcHeader && bcSeries.length > 1 ? (
            <>
              <p className="small dim" style={{ marginTop: 0 }}>
                Trading volume was not recorded before 2019, so GE500&rsquo;s
                constituent-selection rule — which ranks by traded value — cannot be
                applied to that period at all. The series below is a{" "}
                <strong className="dim">different index</strong>: every item with enough
                price history and trading coverage, equally weighted. It is published
                separately and is never chained onto GE500 or GE500 Equal Weight.
              </p>
              <div className="row" style={{ marginBottom: 8 }}>
                <ProvenanceBadge tier="BACKCAST" source="weirdgloop" />
                <span className="mono small">
                  {bcSeries[0].date} → {bcSeries[bcSeries.length - 1].date}
                </span>
              </div>
              <LineChart
                points={bcSeries}
                height={190}
                valueFormat={(v) => v.toFixed(0)}
              />
            </>
          ) : (
            <p className="small faint" style={{ marginTop: 0 }}>
              No backcast series is published.
            </p>
          )}
        </Panel>
      </div>

      <div className="section">
        <Panel title="Related">
          <p className="small dim" style={{ margin: 0 }}>
            <Link href="/indices/ge500">GE500</Link> ·{" "}
            <Link href="/markets">Market screens</Link> ·{" "}
            <Link href="/methodology#weighting">How weights are set</Link>
          </p>
        </Panel>
      </div>
    </>
  );
}
