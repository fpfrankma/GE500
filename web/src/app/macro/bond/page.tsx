import type { Metadata } from "next";
import Link from "next/link";
import { LineChart } from "@/components/Chart";
import { ProvenanceLegend } from "@/components/Badges";
import { Panel, Stat } from "@/components/Panels";
import { fmtGpExact, fmtPct, toneOf } from "@/lib/format";
import { getMacroSeries } from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

export const metadata: Metadata = {
  title: "Old School Bond — gp price and purchasing power",
  description:
    "The gp price of the Old School Bond over time, and the inverse purchasing-power series. The Bond links an in-game item to a product sold for real currency, which makes it a useful monetary benchmark.",
  alternates: { canonical: "/macro/bond" },
};

function changeOver(points: { date: string; value: number }[], days: number) {
  if (points.length < 2) return null;
  const last = points[points.length - 1];
  const targetTime = new Date(`${last.date}T00:00:00Z`).getTime() - days * 86400000;
  let prior = points[0];
  for (const p of points) {
    if (new Date(`${p.date}T00:00:00Z`).getTime() <= targetTime) prior = p;
    else break;
  }
  return prior.value > 0 ? last.value / prior.value - 1 : null;
}

export default async function BondPage() {
  const bond = await getMacroSeries("BOND_GP");
  if (bond.length < 2) {
    return (
      <div className="section">
        <h1 className="page-title">Old School Bond</h1>
        <p className="dim">No bond series published yet.</p>
      </div>
    );
  }

  const latest = bond[bond.length - 1];
  const first = bond[0];
  // Purchasing power of gp expressed against the bond, indexed to 100 at the
  // start of the series: if the bond costs more gp, each gp buys less bond.
  const power = bond.map((p) => ({
    ...p,
    value: (first.value / p.value) * 100,
  }));

  const d30 = changeOver(bond, 30);
  const d365 = changeOver(bond, 365);
  const all = first.value > 0 ? latest.value / first.value - 1 : null;

  return (
    <>
      <Beacon route="/macro/bond" />
      <div className="section">
        <div className="crumb">Macro</div>
        <h1 className="page-title">Old School Bond</h1>
        <p className="lede" style={{ maxWidth: "82ch" }}>
          The Bond is excluded from GE500 because it does not behave like a good. It is
          redeemable for membership, which means it is the one tradeable item whose
          supply is tied to a product sold for real currency. That makes its gp price a
          useful monetary benchmark for the in-game economy.
        </p>
      </div>

      <div className="section panel">
        <div className="hero-quote">
          <div>
            <div className="hero-name">OLD SCHOOL BOND · GP</div>
            <div className="hero-value">{fmtGpExact(latest.value)}</div>
          </div>
          <div className="hero-returns">
            <div className="hero-return-item">
              <span className="k">30D</span>
              <span className={`v ${toneOf(d30)}`}>{fmtPct(d30)}</span>
            </div>
            <div className="hero-return-item">
              <span className="k">1Y</span>
              <span className={`v ${toneOf(d365)}`}>{fmtPct(d365)}</span>
            </div>
            <div className="hero-return-item">
              <span className="k">Since {first.date.slice(0, 4)}</span>
              <span className={`v ${toneOf(all)}`}>{fmtPct(all)}</span>
            </div>
          </div>
        </div>
        <LineChart
          points={bond}
          height={320}
          valueFormat={(v) => `${(v / 1e6).toFixed(1)}M`}
        />
        <ProvenanceLegend
          tiers={bond.map((p) => p.provenance)}
          observedFrom={bond.find((p) => p.provenance === "OBSERVED")?.date ?? null}
        />
      </div>

      <div className="section grid grid-2">
        <Panel title={`GP purchasing power vs the Bond (${first.date} = 100)`} flush>
          <LineChart
            points={power}
            height={230}
            showProvenance={false}
            accent="var(--accent)"
            valueFormat={(v) => v.toFixed(0)}
          />
          <div className="legend">
            <span className="legend-item">
              This is the inverse of the chart above, rescaled. A falling line means a
              Bond costs more gp, so each gp buys less of it.
            </span>
          </div>
          <div className="stat-grid">
            <Stat
              label="Purchasing power now"
              value={power[power.length - 1].value.toFixed(1)}
              sub={`vs 100 at ${first.date}`}
            />
            <Stat label="Bond price now" value={`${fmtGpExact(latest.value)} gp`} />
          </div>
        </Panel>

        <Panel title="How to read this — and how not to">
          <div className="small dim">
            <p style={{ marginTop: 0 }}>
              <strong className="dim">What it is.</strong> The gp price at which players
              trade Bonds with each other on the Grand Exchange, from the same historical
              sources as the rest of this site.
            </p>
            <p>
              <strong className="dim">Why it is interesting.</strong> Almost every other
              price in the game is gp measured against gp. The Bond is the one item whose
              supply enters the economy through a real-money purchase, so its gp price
              moves with both in-game gold creation and outside demand for membership. It
              is the closest thing the game has to a monetary anchor.
            </p>
            <p>
              <strong className="dim">What it is not.</strong> This is not an exchange
              rate between gp and any real currency, and nothing here should be read as
              one. Bond pricing in real currency is set by Jagex, not by a market;
              redemption is one-way; and the gp price reflects in-game supply and demand,
              not a convertible rate. The purchasing-power series above is a
              presentational inverse of the gp price and nothing more.
            </p>
            <p>
              Real-world trading of in-game currency violates the game&rsquo;s rules. This
              page describes an in-game market and takes no view on anything outside it.
            </p>
            <p>
              <Link href="/methodology#exclusions">Why the Bond is excluded from GE500 →</Link>
            </p>
          </div>
        </Panel>
      </div>
    </>
  );
}
