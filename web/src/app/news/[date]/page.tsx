import type { Metadata } from "next";
import Link from "next/link";
import { isDate } from "@/lib/params";
import { notFound } from "next/navigation";
import { Panel, Stat } from "@/components/Panels";
import { fmtDateLong, fmtGp, fmtIndex, fmtPct, itemHref, sectorSlug, toneOf } from "@/lib/format";
import { getReport, getReportDates } from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

type Facts = {
  ge500?: { value?: number; ret_1d?: number; provenance?: string; constituents?: number };
  ge500_equal?: { value?: number; ret_1d?: number } | null;
  breadth?: {
    pct_up?: number;
    pct_down?: number;
    pct_above_ma30?: number;
    n_comparable?: number;
    new_30d_highs?: number;
    new_30d_lows?: number;
  } | null;
  sectors?: { sector: string; name: string; ret_1d: number }[];
  gainers?: { name: string; slug: string; ret_1d: number; sector: string }[];
  losers?: { name: string; slug: string; ret_1d: number; sector: string }[];
  most_active?: { name: string; slug: string; traded_value: number; ret_1d: number }[];
  top_contributors?: {
    item_id: number; name: string; slug: string; contribution: number; weight: number;
  }[];
  bottom_contributors?: {
    item_id: number; name: string; slug: string; contribution: number; weight: number;
  }[];
  activity_gp_7d?: number | null;
};

export async function generateStaticParams() {
  const dates = await getReportDates(10);
  return dates.map((date) => ({ date }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ date: string }>;
}): Promise<Metadata> {
  const { date } = await params;
  const report = isDate(date) ? await getReport(date) : null;
  if (!report) return { title: "Report not found" };
  return {
    title: `${report.headline} — ${date}`,
    description: report.summary,
    alternates: { canonical: `/news/${date}` },
  };
}

export default async function ReportPage({
  params,
}: {
  params: Promise<{ date: string }>;
}) {
  const { date } = await params;
  if (!isDate(date)) notFound();
  const report = await getReport(date);
  if (!report) notFound();

  const facts = report.facts as Facts;
  const sectors = facts.sectors ?? [];
  const best = sectors[0];
  const worst = sectors.at(-1);

  return (
    <>
      <Beacon route="/news/[date]" />
      <div className="section">
        <div className="crumb">
          <Link href="/news">Market report</Link> · {date}
        </div>
        <h1 className="page-title" style={{ fontSize: 26 }}>
          {report.headline}
        </h1>
        <p className="faint small">{fmtDateLong(report.date)} · market close</p>
      </div>

      <div className="section grid grid-hero">
        <Panel title="Report">
          {report.paragraphs.map((p, i) => (
            <p className="summary-text" key={i} style={{ marginBottom: 10 }}>
              {p}
            </p>
          ))}
          <p className="tiny faint" style={{ marginTop: 16, marginBottom: 0 }}>
            Generator: <code>{report.generator}</code>. Sentences are selected by fixed
            rules from the published figures below. No language model is involved and no
            number in this text is generated.
          </p>
        </Panel>

        <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
          <Panel title="Close" flush>
            <div className="stat-grid">
              <Stat
                label="GE500"
                value={facts.ge500?.value ? fmtIndex(facts.ge500.value) : "—"}
                sub={fmtPct(facts.ge500?.ret_1d)}
                tone={toneOf(facts.ge500?.ret_1d)}
              />
              <Stat
                label="Equal weight"
                value={
                  facts.ge500_equal?.value ? fmtIndex(facts.ge500_equal.value) : "—"
                }
                sub={fmtPct(facts.ge500_equal?.ret_1d)}
                tone={toneOf(facts.ge500_equal?.ret_1d)}
              />
              <Stat
                label="Advancing"
                value={
                  facts.breadth?.pct_up != null
                    ? `${(facts.breadth.pct_up * 100).toFixed(0)}%`
                    : "—"
                }
                sub={
                  facts.breadth?.n_comparable
                    ? `of ${facts.breadth.n_comparable.toLocaleString()}`
                    : undefined
                }
                tone={
                  facts.breadth?.pct_up != null
                    ? facts.breadth.pct_up > 0.5
                      ? "up"
                      : "down"
                    : undefined
                }
              />
              <Stat
                label="New highs / lows"
                value={`${facts.breadth?.new_30d_highs ?? "—"} / ${facts.breadth?.new_30d_lows ?? "—"}`}
              />
              <Stat
                label="Trading activity"
                value={
                  facts.activity_gp_7d ? `${fmtGp(facts.activity_gp_7d)} gp` : "—"
                }
                sub="7d average"
              />
              <Stat
                label="Constituents"
                value={facts.ge500?.constituents ?? "—"}
              />
            </div>
          </Panel>

          <Panel title="Sector leadership" flush>
            <div className="scroll-x">
              <table className="table">
                <tbody>
                  {sectors.map((s) => (
                    <tr key={s.sector}>
                      <td className="name">
                        <Link href={`/sector/${sectorSlug(s.sector)}`}>{s.name}</Link>
                      </td>
                      <td className={`num ${toneOf(s.ret_1d)}`}>{fmtPct(s.ret_1d)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        </div>
      </div>

      <div className="section grid grid-3">
        <Panel title="Added most to the index" flush>
          <ContribTable rows={facts.top_contributors ?? []} />
        </Panel>
        <Panel title="Subtracted most from the index" flush>
          <ContribTable rows={facts.bottom_contributors ?? []} />
        </Panel>
        <Panel title="Most active" flush>
          <div className="scroll-x">
            <table className="table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Traded value</th>
                  <th>1D</th>
                </tr>
              </thead>
              <tbody>
                {(facts.most_active ?? []).map((m) => (
                  <tr key={m.slug}>
                    <td className="name">{m.name}</td>
                    <td className="num">{fmtGp(m.traded_value)}</td>
                    <td className={`num ${toneOf(m.ret_1d)}`}>{fmtPct(m.ret_1d)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <div className="section grid grid-2">
        <Panel title="Biggest gainers" flush>
          <MoverTable rows={facts.gainers ?? []} />
        </Panel>
        <Panel title="Biggest losers" flush>
          <MoverTable rows={facts.losers ?? []} />
        </Panel>
      </div>

      <div className="section">
        <p className="small faint">
          {best && worst && (
            <>
              Best sector {best.name} {fmtPct(best.ret_1d)}; worst {worst.name}{" "}
              {fmtPct(worst.ret_1d)}.{" "}
            </>
          )}
          <Link href="/news">All reports</Link> ·{" "}
          <Link href="/methodology">Methodology</Link>
        </p>
      </div>
    </>
  );
}

function ContribTable({
  rows,
}: {
  rows: { item_id: number; name: string; slug: string; contribution: number; weight: number }[];
}) {
  if (rows.length === 0)
    return <div className="panel-body faint small">No contribution data.</div>;
  return (
    <div className="scroll-x">
      <table className="table">
        <thead>
          <tr>
            <th>Item</th>
            <th>Weight</th>
            <th>Contribution</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.item_id}>
              <td className="name">
                <Link href={itemHref(r.item_id, r.slug)}>{r.name}</Link>
              </td>
              <td className="num">{fmtPct(r.weight, 2, false)}</td>
              <td className={`num ${toneOf(r.contribution)}`}>
                {fmtPct(r.contribution, 3)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MoverTable({
  rows,
}: {
  rows: { name: string; slug: string; ret_1d: number; sector: string }[];
}) {
  if (rows.length === 0)
    return <div className="panel-body faint small">No movers recorded.</div>;
  return (
    <div className="scroll-x">
      <table className="table">
        <tbody>
          {rows.map((r) => (
            <tr key={r.slug}>
              <td className="name">
                {r.name}
                <span className="sub">{r.sector}</span>
              </td>
              <td className={`num ${toneOf(r.ret_1d)}`}>{fmtPct(r.ret_1d)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
