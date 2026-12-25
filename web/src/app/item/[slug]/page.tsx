import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { LineChart } from "@/components/Chart";
import { Panel, QuoteHeader, Stat } from "@/components/Panels";
import {
  fmtGp,
  fmtGpExact,
  fmtInt,
  fmtPct,
  sectorSlug,
  toneOf,
} from "@/lib/format";
import {
  getIndexableItems,
  getItem,
  getItemMeta,
  getItemSeries,
  getLatestObservation,
} from "@/lib/queries";
import { parseItemId } from "@/lib/params";
import { Beacon } from "@/components/Beacon";

export const revalidate = 300;

const TIER_LABEL: Record<string, string> = {
  extremely_liquid: "Extremely liquid",
  liquid: "Liquid",
  moderately_traded: "Moderately traded",
  thinly_traded: "Thinly traded",
  marginal: "Marginal",
  no_trades: "No recent trades",
};

export async function generateStaticParams() {
  const items = await getIndexableItems(200);
  return items.map((i) => ({ slug: `${i.itemId}-${i.slug}` }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const id = parseItemId(slug);
  const item = id === null ? null : await getItem(id);
  if (!item) return { title: "Item not found" };
  return {
    title: `${item.name} price, volume and history`,
    description: `Current price, daily and monthly change, trading volume, volatility and GE500 membership for ${item.name} on the Old School RuneScape Grand Exchange.`,
    alternates: { canonical: `/item/${item.itemId}-${item.slug}` },
  };
}

export default async function ItemPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const id = parseItemId(slug);
  if (id === null) notFound();

  const [item, meta, series, latest] = await Promise.all([
    getItem(id),
    getItemMeta(id),
    getItemSeries(id, 365),
    getLatestObservation(id),
  ]);
  if (!item) notFound();
  // One address per item: any other text after the id would be one more page to render and keep
  if (slug !== `${item.itemId}-${item.slug}`) permanentRedirect(`/item/${item.itemId}-${item.slug}`);

  const spread =
    latest?.highPrice != null && latest?.lowPrice != null && latest.lowPrice > 0
      ? latest.highPrice / latest.lowPrice - 1
      : null;

  return (
    <>
      <Beacon route="/item/[id]" />
      <div className="section">
        <div className="crumb">
          Item
          {item.sector && (
            <>
              {" · "}
              <Link href={`/sector/${sectorSlug(item.sector)}`}>{item.sector}</Link>
            </>
          )}
        </div>
        <h1 className="page-title">{item.name}</h1>
        {meta?.examine && <p className="lede" style={{ marginBottom: 8 }}>{meta.examine}</p>}
        <div className="row wrap small faint">
          <span className="tag">ID {item.itemId}</span>
          {meta?.members !== null && (
            <span className="tag">{meta?.members ? "Members" : "Free-to-play"}</span>
          )}
          {item.liquidityTier && (
            <span className="tag">{TIER_LABEL[item.liquidityTier] ?? item.liquidityTier}</span>
          )}
          {item.inGe500 ? (
            <span className="tag">
              GE500 constituent · rank {item.ge500Rank} ·{" "}
              {fmtPct(item.ge500Weight, 2, false)} weight
            </span>
          ) : item.excludedReason ? (
            <span className="tag" title={item.excludedReason}>
              Excluded from GE500
            </span>
          ) : (
            <span className="tag">Not a GE500 constituent</span>
          )}
        </div>
      </div>

      <div className="section panel">
        <QuoteHeader
          name={item.name.toUpperCase()}
          value={item.price ?? 0}
          ret1d={item.ret1d}
          valueFormatter={(v) => (v ? fmtGpExact(v) : "—")}
          changeSuffix="gp"
          returns={[
            { label: "7D", value: item.ret7d },
            { label: "30D", value: item.ret30d },
          ]}
        />
        <LineChart
          points={series.map((p) => ({ date: p.date, value: p.value }))}
          height={300}
          showProvenance={false}
          accent="var(--recon)"
          valueFormat={(v) => fmtGp(v, 1)}
        />
        <div className="legend">
          <span className="legend-item">
            Representative daily price, last 12 months. This is the blended daily price
            described in the{" "}
            <Link href="/methodology#price">methodology</Link> — the volume-weighted
            blend of the day&rsquo;s instant-buy and instant-sell averages.
          </span>
        </div>
        <div className="stat-grid">
          <Stat label="Volume (1D)" value={fmtInt(item.totalVolume)} sub="units traded" />
          <Stat label="Traded value (1D)" value={`${fmtGp(item.tradedValue)} gp`} />
          <Stat
            label="Median traded value"
            value={`${fmtGp(item.medianTv90d)} gp`}
            sub="90-day median, per day"
          />
          <Stat
            label="30D volatility"
            value={fmtPct(item.volatility30d, 1, false)}
            sub="daily return std dev"
          />
          <Stat label="30D high" value={fmtGpExact(item.high30d)} />
          <Stat label="30D low" value={fmtGpExact(item.low30d)} />
          <Stat label="7D average" value={fmtGpExact(item.ma7d)} />
          <Stat label="30D average" value={fmtGpExact(item.ma30d)} />
        </div>
      </div>

      <div className="section grid grid-2">
        <Panel title="Latest market observation">
          {latest ? (
            <>
              <div className="stat-grid" style={{ border: "none" }}>
                <Stat
                  label="Latest instant-buy"
                  value={fmtGpExact(latest.highPrice)}
                  sub={
                    latest.highTime
                      ? `last seen ${latest.highTime.toISOString().slice(0, 16).replace("T", " ")}Z`
                      : "not seen"
                  }
                />
                <Stat
                  label="Latest instant-sell"
                  value={fmtGpExact(latest.lowPrice)}
                  sub={
                    latest.lowTime
                      ? `last seen ${latest.lowTime.toISOString().slice(0, 16).replace("T", " ")}Z`
                      : "not seen"
                  }
                />
                <Stat
                  label="Gap"
                  value={spread === null ? "—" : fmtPct(spread, 2, false)}
                  sub="instant-buy over instant-sell"
                />
              </div>
              <p className="tiny faint" style={{ marginTop: 12, marginBottom: 0 }}>
                These are the most recent instant-buy and instant-sell transaction prices
                reported by the OSRS Wiki real-time prices feed. They are trade
                observations, not an order book: there is no published queue of resting
                offers, so this is not a bid and ask.
              </p>
            </>
          ) : (
            <p className="small faint" style={{ marginTop: 0 }}>
              No recent observation recorded for this item.
            </p>
          )}
        </Panel>

        <Panel title="Reference">
          <div className="stat-grid" style={{ border: "none" }}>
            <Stat label="Buy limit" value={meta?.buyLimit ? fmtInt(meta.buyLimit) : "—"} sub="per 4 hours" />
            <Stat label="High alchemy" value={fmtGpExact(meta?.highAlch)} />
            <Stat label="Low alchemy" value={fmtGpExact(meta?.lowAlch)} />
            <Stat
              label="Sector"
              value={
                item.sector ? (
                  <Link href={`/sector/${sectorSlug(item.sector)}`}>{item.sector}</Link>
                ) : (
                  "—"
                )
              }
              sub={item.subindustry ?? undefined}
            />
          </div>
          {item.excludedReason && (
            <div className="note" style={{ marginBottom: 0 }}>
              <strong>Excluded from GE500.</strong> {item.excludedReason}. The item still
              trades normally and its price here is unmodified; it is simply not counted
              as an index constituent.
            </div>
          )}
          {item.inGe500 && (
            <p className="tiny faint" style={{ marginTop: 12, marginBottom: 0 }}>
              Index valuation may differ from the displayed price on days with an extreme
              move, because the index applies a ±50% daily speed limit when valuing a
              constituent. The price shown on this page is always the unmodified market
              price.
            </p>
          )}
        </Panel>
      </div>

      <div className="section">
        <p className="small faint">
          Data as of {item.date}. <Link href="/methodology">Methodology</Link> ·{" "}
          <Link href="/markets">Market screens</Link>
        </p>
      </div>
    </>
  );
}
