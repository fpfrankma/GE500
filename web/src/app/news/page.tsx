import type { Metadata } from "next";
import Link from "next/link";
import { Panel } from "@/components/Panels";
import { fmtDate } from "@/lib/format";
import { getReport, getReportDates } from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

export const metadata: Metadata = {
  title: "Daily market report",
  description:
    "The GE500 daily market report: index level, breadth, sector leadership and the constituents that moved the index, generated deterministically from published data.",
  alternates: { canonical: "/news" },
};

export default async function NewsIndexPage() {
  const [latest, dates] = await Promise.all([getReport(), getReportDates(90)]);

  return (
    <>
      <Beacon route="/news" />
      <div className="section">
        <div className="crumb">Market report</div>
        <h1 className="page-title">Daily market report</h1>
        <p className="lede" style={{ maxWidth: "80ch" }}>
          Published for each trading day from the same data that produces the indices.
          Sentence selection is rule-based and every figure is read from the database, so
          the report cannot contain a number the market did not produce.
        </p>
      </div>

      {latest && (
        <div className="section">
          <Panel
            title={`Latest — ${fmtDate(latest.date)}`}
            action={
              <Link href={`/news/${latest.date}`} className="tiny faint">
                Permalink →
              </Link>
            }
          >
            <h2 style={{ margin: "0 0 10px", fontSize: 19, fontWeight: 600 }}>
              {latest.headline}
            </h2>
            {latest.paragraphs.map((p, i) => (
              <p className="summary-text" key={i} style={{ marginBottom: 8 }}>
                {p}
              </p>
            ))}
          </Panel>
        </div>
      )}

      <div className="section">
        <Panel title="Archive" flush>
          <div className="scroll-x">
            <table className="table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th style={{ textAlign: "left" }}>Report</th>
                </tr>
              </thead>
              <tbody>
                {dates.map((d) => (
                  <tr key={d}>
                    <td className="num">
                      <Link href={`/news/${d}`}>{d}</Link>
                    </td>
                    <td style={{ textAlign: "left" }} className="dim">
                      <Link href={`/news/${d}`}>{fmtDate(d)} market close</Link>
                    </td>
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
