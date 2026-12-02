import Link from "next/link";
import { Sparkline } from "./Chart";
import { ProvenanceBadge } from "./Badges";
import {
  fmtGp,
  fmtGpExact,
  fmtIndex,
  fmtPct,
  itemHref,
  toneOf,
} from "@/lib/format";
import type { ItemRow, SectorRow } from "@/lib/queries";

export function Panel({
  title,
  action,
  children,
  flush = false,
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  flush?: boolean;
}) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h2 className="panel-title">{title}</h2>
        {action}
      </div>
      <div className={`panel-body${flush ? " flush" : ""}`}>{children}</div>
    </section>
  );
}

export function Stat({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  tone?: string;
}) {
  return (
    <div className="stat">
      <span className="k">{label}</span>
      <span className={`v ${tone ?? ""}`}>{value}</span>
      {sub && <span className="sub">{sub}</span>}
    </div>
  );
}

export function SectorBoard({ rows }: { rows: SectorRow[] }) {
  return (
    <div>
      {rows.map((s) => (
        <Link href={`/sector/${s.slug}`} key={s.code} className="sector-row">
          <span className="label">{s.name}</span>
          <Sparkline values={s.spark} tone={toneOf(s.ret30d)} />
          <span className={`n ${toneOf(s.ret1d)}`}>{fmtPct(s.ret1d)}</span>
          <span className={`n ${toneOf(s.ret30d)} hide-sm`}>{fmtPct(s.ret30d)}</span>
        </Link>
      ))}
    </div>
  );
}

type Column = "price" | "change" | "value" | "volume" | "volatility" | "weight" | "ratio";

const HEADERS: Record<Column, string> = {
  price: "Price",
  change: "1D",
  value: "Traded value",
  volume: "Volume",
  volatility: "30D vol",
  weight: "Weight",
  ratio: "Vol vs 30D",
};

export function ItemTable({
  items,
  columns = ["price", "change", "value"],
  showSector = true,
  emptyMessage = "No items match this screen today.",
}: {
  items: ItemRow[];
  columns?: Column[];
  showSector?: boolean;
  emptyMessage?: string;
}) {
  if (items.length === 0) {
    return <div className="panel-body faint small">{emptyMessage}</div>;
  }
  const cell = (item: ItemRow, col: Column) => {
    switch (col) {
      case "price":
        return <td className="num" key={col}>{fmtGpExact(item.price)}</td>;
      case "change":
        return (
          <td className={`num ${toneOf(item.ret1d)}`} key={col}>
            {fmtPct(item.ret1d)}
          </td>
        );
      case "value":
        return <td className="num" key={col}>{fmtGp(item.tradedValue)}</td>;
      case "volume":
        return (
          <td className="num" key={col}>
            {item.totalVolume === null ? "—" : item.totalVolume.toLocaleString("en-US")}
          </td>
        );
      case "volatility":
        return <td className="num" key={col}>{fmtPct(item.volatility30d, 1, false)}</td>;
      case "weight":
        return <td className="num" key={col}>{fmtPct(item.ge500Weight, 2, false)}</td>;
      case "ratio":
        return (
          <td className="num" key={col}>
            {item.volumeRatio30d === null ? "—" : `${item.volumeRatio30d.toFixed(1)}x`}
          </td>
        );
    }
  };

  return (
    <div className="scroll-x">
      <table className="table">
        <thead>
          <tr>
            <th>Item</th>
            {columns.map((c) => (
              <th key={c}>{HEADERS[c]}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.itemId}>
              <td className="name">
                <Link href={itemHref(item.itemId, item.slug)}>{item.name}</Link>
                {showSector && item.sector && (
                  <span className="sub">{item.sector}</span>
                )}
              </td>
              {columns.map((c) => cell(item, c))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function QuoteHeader({
  name,
  value,
  ret1d,
  returns,
  provenance,
  source,
  valueFormatter = fmtIndex,
  changeSuffix,
}: {
  name: string;
  value: number;
  ret1d: number | null;
  returns: { label: string; value: number | null }[];
  provenance?: string;
  source?: string;
  valueFormatter?: (v: number | null) => string;
  changeSuffix?: string;
}) {
  const points = ret1d !== null ? value - value / (1 + ret1d) : null;
  return (
    <div className="hero-quote">
      <div>
        <div className="hero-name">
          {name}
          {provenance && (
            <>
              {" "}
              <ProvenanceBadge tier={provenance} source={source} compact />
            </>
          )}
        </div>
        <div className="hero-value">{valueFormatter(value)}</div>
      </div>
      <div className={`hero-change arrow ${toneOf(ret1d)}`}>
        <span>
          {points === null
            ? "—"
            : `${points > 0 ? "+" : ""}${points.toFixed(2)}`}
        </span>
        <span>({fmtPct(ret1d)})</span>
        {changeSuffix && <span className="faint small">{changeSuffix}</span>}
      </div>
      <div className="hero-returns">
        {returns.map((r) => (
          <div className="hero-return-item" key={r.label}>
            <span className="k">{r.label}</span>
            <span className={`v ${toneOf(r.value)}`}>{fmtPct(r.value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
