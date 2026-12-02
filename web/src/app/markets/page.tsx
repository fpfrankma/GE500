import type { Metadata } from "next";
import Link from "next/link";
import { ItemTable, Panel, Stat } from "@/components/Panels";
import { fmtPct, sectorSlug } from "@/lib/format";
import { getAllSectors, getBreadth, getScreen } from "@/lib/queries";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

export const metadata: Metadata = {
  title: "Market screens — gainers, losers, volume and breadth",
  description:
    "Biggest gainers and losers, most active items by traded value and unit volume, highest volatility, new 30-day highs and lows, unusual volume and market breadth for the Old School RuneScape Grand Exchange.",
  alternates: { canonical: "/markets" },
};

export default async function MarketsPage({
  searchParams,
}: {
  searchParams: Promise<{ sector?: string }>;
}) {
  const { sector: sectorParam } = await searchParams;
  const sectors = await getAllSectors();
  const sector = sectors.find((s) => sectorSlug(s) === sectorParam);
  const opts = sector ? { sector } : {};

  const [gainers, losers, activeValue, activeVolume, volatile, highs, lows, unusual, breadth] =
    await Promise.all([
      getScreen("gainers", 15, opts),
      getScreen("losers", 15, opts),
      getScreen("active_value", 15, opts),
      getScreen("active_volume", 15, opts),
      getScreen("volatile", 15, opts),
      getScreen("new_highs", 15, opts),
      getScreen("new_lows", 15, opts),
      getScreen("unusual", 15, opts),
      getBreadth(sector ?? "MARKET", 3),
    ]);

  const latest = breadth.at(-1);

  return (
    <>
      <Beacon route="/markets" />
      <div className="section">
        <div className="crumb">Screens</div>
        <h1 className="page-title">Markets</h1>
        <p className="lede" style={{ maxWidth: "80ch" }}>
          Every screen below is restricted to GE500 constituents, so a &ldquo;top
          gainer&rdquo; is an item that actually trades rather than a thin print in the
          tail of the item list.
        </p>
      </div>

      <div className="section panel">
        <div className="panel-head">
          <h2 className="panel-title">
            {sector ? `${sector} breadth` : "Market breadth"}
          </h2>
          <div className="range-tabs">
            <Link href="/markets" className={sector ? "" : "active"}>
              All
            </Link>
            {sectors.map((s) => (
              <Link
                key={s}
                href={`/markets?sector=${sectorSlug(s)}`}
                className={sector === s ? "active" : ""}
              >
                {s.split(" ")[0]}
              </Link>
            ))}
          </div>
        </div>
        <div className="stat-grid">
          <Stat
            label="Advancing"
            value={latest?.pctUp != null ? `${(latest.pctUp * 100).toFixed(0)}%` : "—"}
            tone={latest?.pctUp != null ? (latest.pctUp > 0.5 ? "up" : "down") : undefined}
          />
          <Stat
            label="Declining"
            value={latest?.pctDown != null ? `${(latest.pctDown * 100).toFixed(0)}%` : "—"}
          />
          <Stat
            label="Above 30D average"
            value={
              latest?.pctAboveMa30 != null
                ? `${(latest.pctAboveMa30 * 100).toFixed(0)}%`
                : "—"
            }
          />
          <Stat label="New 30D highs" value={latest?.newHighs ?? "—"} tone="up" />
          <Stat label="New 30D lows" value={latest?.newLows ?? "—"} tone="down" />
          <Stat
            label="Items compared"
            value={latest?.nComparable?.toLocaleString() ?? "—"}
          />
        </div>
      </div>

      <div className="section grid grid-2">
        <Panel title="Biggest gainers" flush>
          <ItemTable items={gainers} columns={["price", "change", "value"]} />
        </Panel>
        <Panel title="Biggest losers" flush>
          <ItemTable items={losers} columns={["price", "change", "value"]} />
        </Panel>
        <Panel title="Most active by traded value" flush>
          <ItemTable items={activeValue} columns={["value", "change", "price"]} />
        </Panel>
        <Panel title="Most active by unit volume" flush>
          <ItemTable items={activeVolume} columns={["volume", "change", "price"]} />
        </Panel>
        <Panel title="Highest volatility" flush>
          <ItemTable items={volatile} columns={["volatility", "change", "price"]} />
        </Panel>
        <Panel title="Unusual volume" flush>
          <ItemTable
            items={unusual}
            columns={["ratio", "volume", "change"]}
            emptyMessage="No constituent traded at three times its normal volume today."
          />
        </Panel>
        <Panel title="New 30-day highs" flush>
          <ItemTable
            items={highs}
            columns={["price", "change", "value"]}
            emptyMessage="No constituent set a new 30-day high today."
          />
        </Panel>
        <Panel title="New 30-day lows" flush>
          <ItemTable
            items={lows}
            columns={["price", "change", "value"]}
            emptyMessage="No constituent set a new 30-day low today."
          />
        </Panel>
      </div>
    </>
  );
}
