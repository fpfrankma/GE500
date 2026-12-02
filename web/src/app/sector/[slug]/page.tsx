import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { LineChart } from "@/components/Chart";
import { ProvenanceLegend } from "@/components/Badges";
import { ItemTable, Panel, QuoteHeader, Stat } from "@/components/Panels";
import { fmtPct, sectorSlug, toneOf } from "@/lib/format";
import {
  getSectorRefs,
  getBreadth,
  getIndexHeader,
  getIndexSeries,
  getObservedStart,
  getScreen,
  getSectorBoard,
  getSectorComposition,
} from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

/** Sectors whose eligible universe is small enough that the index carries more
 *  single-item risk than the rest; the page says so explicitly. */
const NARROW_UNIVERSE_NOTE = 40;

async function resolve(slug: string) {
  // The index code comes from the database, never from re-slugifying the name.
  const refs = await getSectorRefs();
  return refs.find((r) => r.slug === slug) ?? null;
}

export async function generateStaticParams() {
  return (await getSectorRefs()).map((r) => ({ slug: r.slug }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const found = await resolve(slug);
  if (!found) return { title: "Sector not found" };
  return {
    title: `${found.sector} Index — OSRS sector performance`,
    description: `Price index, breadth, largest constituents and GE500 contribution for the ${found.sector} sector of the Old School RuneScape Grand Exchange.`,
    alternates: { canonical: `/sector/${slug}` },
  };
}

export default async function SectorPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const found = await resolve(slug);
  if (!found) notFound();

  const [header, series, observedFrom, breadth, board, composition, gainers, losers, active] =
    await Promise.all([
      getIndexHeader(found.code),
      getIndexSeries(found.code, "MAX"),
      getObservedStart(found.code),
      getBreadth(found.sector, 90),
      getSectorBoard(),
      getSectorComposition("GE500"),
      getScreen("gainers", 8, { sector: found.sector }),
      getScreen("losers", 8, { sector: found.sector }),
      getScreen("active_value", 8, { sector: found.sector }),
    ]);
  if (!header) notFound();

  const latestBreadth = breadth.at(-1);
  const ge500Weight = composition.find((c) => c.sector === found.sector);
  const narrow = (header.constituents ?? 0) < NARROW_UNIVERSE_NOTE;

  return (
    <>
      <Beacon route="/sector/[slug]" />
      <div className="section">
        <div className="crumb">Sector index</div>
        <h1 className="page-title">{found.sector}</h1>
        <p className="lede" style={{ maxWidth: "80ch" }}>{header.description}</p>
      </div>

      {narrow && (
        <div className="note">
          <strong>Narrow universe.</strong> Only {header.constituents} items in this
          sector clear the GE500 eligibility screens, so its index is more concentrated
          than the market as a whole and a single item can move it noticeably. The
          per-constituent cap is widened to the tightest level that is arithmetically
          feasible for a basket this size, and the effective number of constituents below
          shows the practical diversification.
        </div>
      )}

      <div className="section panel">
        <QuoteHeader
          name={found.sector.toUpperCase()}
          value={header.value}
          ret1d={header.ret1d}
          provenance={header.provenance}
          source={header.source}
          returns={[
            { label: "7D", value: header.ret7d },
            { label: "30D", value: header.ret30d },
            { label: "YTD", value: header.retYtd },
            { label: "All", value: header.retAll },
          ]}
        />
        <LineChart points={series} height={310} valueFormat={(v) => v.toFixed(0)} />
        <ProvenanceLegend
          tiers={series.map((p) => p.provenance)}
          observedFrom={observedFrom}
        />
        <div className="stat-grid">
          <Stat label="Constituents" value={header.constituents ?? "—"} />
          <Stat
            label="Effective N"
            value={header.effectiveN ? header.effectiveN.toFixed(0) : "—"}
          />
          <Stat label="Largest weight" value={fmtPct(header.top1Weight, 2, false)} />
          <Stat label="Top 10 weight" value={fmtPct(header.top10Weight, 1, false)} />
          <Stat
            label="GE500 weight"
            value={ge500Weight ? fmtPct(ge500Weight.weight, 2, false) : "—"}
            sub="share of the headline index"
          />
          <Stat
            label="Advancing"
            value={
              latestBreadth?.pctUp != null
                ? `${(latestBreadth.pctUp * 100).toFixed(0)}%`
                : "—"
            }
            tone={
              latestBreadth?.pctUp != null
                ? latestBreadth.pctUp > 0.5
                  ? "up"
                  : "down"
                : undefined
            }
            sub={
              latestBreadth ? `of ${latestBreadth.nComparable} items` : "sector breadth"
            }
          />
        </div>
      </div>

      <div className="section grid grid-3">
        <Panel title="Gainers" flush>
          <ItemTable items={gainers} columns={["price", "change"]} showSector={false} />
        </Panel>
        <Panel title="Losers" flush>
          <ItemTable items={losers} columns={["price", "change"]} showSector={false} />
        </Panel>
        <Panel title="Most active" flush>
          <ItemTable items={active} columns={["value", "change"]} showSector={false} />
        </Panel>
      </div>

      <div className="section">
        <Panel title="All sectors today" flush>
          <div className="scroll-x">
            <table className="table">
              <thead>
                <tr>
                  <th>Sector</th>
                  <th>Level</th>
                  <th>1D</th>
                  <th>7D</th>
                  <th>30D</th>
                  <th>Items</th>
                </tr>
              </thead>
              <tbody>
                {board.map((s) => (
                  <tr
                    key={s.code}
                    style={
                      s.sector === found.sector
                        ? { background: "var(--bg-panel-2)" }
                        : undefined
                    }
                  >
                    <td className="name">
                      <Link href={`/sector/${s.slug}`}>{s.name}</Link>
                    </td>
                    <td className="num">{s.value.toFixed(1)}</td>
                    <td className={`num ${toneOf(s.ret1d)}`}>{fmtPct(s.ret1d)}</td>
                    <td className={`num ${toneOf(s.ret7d)}`}>{fmtPct(s.ret7d)}</td>
                    <td className={`num ${toneOf(s.ret30d)}`}>{fmtPct(s.ret30d)}</td>
                    <td className="num faint">{s.constituents ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </>
  );
}
