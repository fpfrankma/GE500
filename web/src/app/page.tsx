import Link from "next/link";
import { LineChart } from "@/components/Chart";
import { ProvenanceLegend } from "@/components/Badges";
import { ItemTable, Panel, QuoteHeader, SectorBoard, Stat } from "@/components/Panels";
import { fmtGp, fmtIndex, fmtPct, toneOf } from "@/lib/format";
import { PANEL_LABELS } from "@/lib/provenance";
import {
  getBreadth,
  getDailyValues,
  getIndexHeader,
  getIndexSeries,
  getObservedStart,
  getMacroSeries,
  getReport,
  getScreen,
  getSectorBoard,
} from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

// Market data tolerates minutes of staleness; this keeps the database idle
// under a traffic spike because Next serves cached HTML.
export const revalidate = 300;

export default async function HomePage() {
  const [ge, ew, series, observedStart, sectors, breadthSeries, report, gainers, losers, active, unusual, activity] =
    await Promise.all([
      getIndexHeader("GE500"),
      getIndexHeader("GE500EW"),
      getIndexSeries("GE500", "MAX"),
      getObservedStart("GE500"),
      getSectorBoard(),
      getBreadth("MARKET", 120),
      getReport(),
      getScreen("gainers", 6),
      getScreen("losers", 6),
      getScreen("active_value", 6),
      getScreen("unusual", 6),
      getMacroSeries("ACTIVITY_GP_7D"),
    ]);

  if (!ge) {
    return (
      <div className="section panel">
        <div className="panel-body">
          <h1 className="page-title">No published index data</h1>
          <p className="dim">
            Run <code>python -m ge500 publish run</code> to build the read models.
          </p>
        </div>
      </div>
    );
  }

  const breadth = breadthSeries.at(-1);
  const bestSector = sectors[0];
  const worstSector = sectors.at(-1);
  const activityLatest = activity.at(-1)?.value ?? null;
  const activityPanel = PANEL_LABELS[activity.at(-1)?.panel ?? ""];
  const realizedVol = realizedVolatility(await getDailyValues("GE500", 31));

  return (
    <>
      <Beacon route="/" />
      <div className="section grid grid-hero">
        <div className="panel">
          <QuoteHeader
            name="GE500"
            value={ge.value}
            ret1d={ge.ret1d}
            provenance={ge.provenance}
            source={ge.source}
            returns={[
              { label: "7D", value: ge.ret7d },
              { label: "30D", value: ge.ret30d },
              { label: "YTD", value: ge.retYtd },
              { label: "Since 2019", value: ge.retAll },
            ]}
          />
          <LineChart
            points={series}
            height={330}
            valueFormat={(v) => v.toFixed(0)}
          />
          <ProvenanceLegend
            tiers={series.map((p) => p.provenance)}
            observedFrom={observedStart}
          />
          <div className="stat-grid">
            <Stat label="Constituents" value={ge.constituents ?? "—"} />
            <Stat
              label="Effective N"
              value={ge.effectiveN ? ge.effectiveN.toFixed(0) : "—"}
              sub="diversification"
            />
            <Stat
              label="Top 10 weight"
              value={fmtPct(ge.top10Weight, 1, false)}
            />
            <Stat label="Largest weight" value={fmtPct(ge.top1Weight, 2, false)} />
          </div>
        </div>

        <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
          <Panel title="Market internals" flush>
            <div className="stat-grid">
              <Stat
                label="GE500 Equal Weight"
                value={fmtPct(ew?.ret1d)}
                tone={toneOf(ew?.ret1d)}
                sub={ew ? fmtIndex(ew.value) : undefined}
              />
              <Stat
                label="Advancing"
                value={breadth?.pctUp != null ? `${(breadth.pctUp * 100).toFixed(0)}%` : "—"}
                tone={breadth?.pctUp != null ? (breadth.pctUp > 0.5 ? "up" : "down") : undefined}
                sub={breadth ? `of ${breadth.nComparable.toLocaleString()} items` : undefined}
              />
              <Stat
                label="Above 30D avg"
                value={
                  breadth?.pctAboveMa30 != null
                    ? `${(breadth.pctAboveMa30 * 100).toFixed(0)}%`
                    : "—"
                }
              />
              <Stat
                label="New highs / lows"
                value={`${breadth?.newHighs ?? "—"} / ${breadth?.newLows ?? "—"}`}
                sub="30 day"
              />
              <Stat
                label="Trading activity"
                value={activityLatest ? `${fmtGp(activityLatest)} gp` : "—"}
                sub={activityPanel ? `7d avg per day · ${activityPanel}` : "7d avg per day"}
              />
              <Stat
                label="Realized volatility"
                value={realizedVol !== null ? fmtPct(realizedVol, 1, false) : "—"}
                sub="30d, annualized"
              />
            </div>
          </Panel>

          <Panel
            title="Market summary"
            action={
              report ? (
                <Link href={`/news/${report.date}`} className="tiny faint">
                  Full report →
                </Link>
              ) : null
            }
          >
            {report ? (
              <p className="summary-text">{report.summary}</p>
            ) : (
              <p className="faint small">No report generated yet.</p>
            )}
            <p className="tiny faint" style={{ marginTop: 10, marginBottom: 0 }}>
              Generated deterministically from published data. Every figure is read
              from the database; no text is model-generated.
            </p>
          </Panel>
        </div>
      </div>

      <div className="section grid grid-2">
        <Panel
          title="Sectors"
          flush
          action={<span className="tiny faint">1D · 30D</span>}
        >
          <SectorBoard rows={sectors} />
        </Panel>

        <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
          <Panel
            title="Headline vs typical item"
            action={
              <Link href="/indices/ge500-equal" className="tiny faint">
                Compare →
              </Link>
            }
          >
            <p className="small dim" style={{ marginTop: 0 }}>
              GE500 weights constituents by how much trading value flows through them,
              so it tracks where the money moves. GE500 Equal Weight gives every
              constituent the same voice, so it tracks the typical item. When they
              disagree, the market moved for a narrow reason.
            </p>
            <div className="stat-grid" style={{ marginTop: 12 }}>
              <Stat label="GE500 1D" value={fmtPct(ge.ret1d)} tone={toneOf(ge.ret1d)} />
              <Stat
                label="Equal weight 1D"
                value={fmtPct(ew?.ret1d)}
                tone={toneOf(ew?.ret1d)}
              />
              <Stat
                label="Spread"
                value={
                  ew?.ret1d != null && ge.ret1d != null
                    ? fmtPct(ew.ret1d - ge.ret1d)
                    : "—"
                }
                tone={
                  ew?.ret1d != null && ge.ret1d != null
                    ? toneOf(ew.ret1d - ge.ret1d)
                    : undefined
                }
              />
            </div>
          </Panel>

          <Panel title="Sector leadership">
            <div className="grid grid-2">
              <div>
                <div className="tiny faint">LEADING</div>
                {bestSector && (
                  <div className="row" style={{ marginTop: 4 }}>
                    <Link href={`/sector/${bestSector.slug}`} style={{ fontSize: 15 }}>
                      {bestSector.name}
                    </Link>
                    <span className={`mono ${toneOf(bestSector.ret1d)}`}>
                      {fmtPct(bestSector.ret1d)}
                    </span>
                  </div>
                )}
              </div>
              <div>
                <div className="tiny faint">LAGGING</div>
                {worstSector && (
                  <div className="row" style={{ marginTop: 4 }}>
                    <Link href={`/sector/${worstSector.slug}`} style={{ fontSize: 15 }}>
                      {worstSector.name}
                    </Link>
                    <span className={`mono ${toneOf(worstSector.ret1d)}`}>
                      {fmtPct(worstSector.ret1d)}
                    </span>
                  </div>
                )}
              </div>
            </div>
          </Panel>
        </div>
      </div>

      <div className="section grid grid-4">
        <Panel title="Gainers" flush>
          <ItemTable items={gainers} columns={["price", "change"]} showSector={false} />
        </Panel>
        <Panel title="Losers" flush>
          <ItemTable items={losers} columns={["price", "change"]} showSector={false} />
        </Panel>
        <Panel title="Most active" flush>
          <ItemTable items={active} columns={["value", "change"]} showSector={false} />
        </Panel>
        <Panel title="Unusual volume" flush>
          <ItemTable
            items={unusual}
            columns={["ratio", "change"]}
            showSector={false}
            emptyMessage="No constituent traded 3x its normal volume today."
          />
        </Panel>
      </div>

      <div className="section">
        <Panel title="What GE500 is" >
          <p className="small dim" style={{ marginTop: 0, maxWidth: "80ch" }}>
            GE500 is a traded-value-weighted index of 500 economically significant
            Grand Exchange items — not a measure of “the value of the OSRS economy”.
            Traded value in this market is heavily concentrated in durable combat
            equipment, so the headline index mostly tracks that activity. The equal
            weight index, market breadth and the sector indices are published
            alongside it precisely so the narrow and broad pictures can be compared
            rather than conflated.{" "}
            <Link href="/methodology">Read the methodology →</Link>
          </p>
        </Panel>
      </div>
    </>
  );
}

/** Annualized 30-day realized volatility of the published index series.
 *  Presentation-level summary of already-published values, not index math. */
function realizedVolatility(values: number[]): number | null {
  const tail = values.slice(-31);
  if (tail.length < 20) return null;
  const rets: number[] = [];
  for (let i = 1; i < tail.length; i++) {
    if (tail[i - 1] > 0) rets.push(tail[i] / tail[i - 1] - 1);
  }
  if (rets.length < 15) return null;
  const mean = rets.reduce((a, b) => a + b, 0) / rets.length;
  const variance =
    rets.reduce((a, b) => a + (b - mean) ** 2, 0) / (rets.length - 1);
  return Math.sqrt(variance) * Math.sqrt(365);
}
