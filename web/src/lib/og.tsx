import { ImageResponse } from "next/og";

export const OG_SIZE = { width: 1200, height: 630 };

const C = {
  bg: "#080a0d",
  panel: "#0e1216",
  line: "#1c242e",
  text: "#e8eef5",
  dim: "#93a1b1",
  faint: "#5d6b7a",
  up: "#37d67a",
  down: "#ff5f56",
  accent: "#f0b429",
};

export function tone(v: number | null | undefined) {
  if (v === null || v === undefined || !Number.isFinite(v)) return C.dim;
  return v > 0 ? C.up : v < 0 ? C.down : C.dim;
}

export function pct(v: number | null | undefined, digits = 2) {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
}

/** Direction marker drawn as SVG. A text glyph like the arrows would make
 *  Satori try to fetch a dynamic font at build time, which fails offline. */
export function Arrow({ value, size = 26 }: { value: number | null | undefined; size?: number }) {
  if (value === null || value === undefined || !Number.isFinite(value) || value === 0) {
    return null;
  }
  const up = value > 0;
  const colour = up ? C.up : C.down;
  return (
    <svg width={size} height={size} viewBox="0 0 10 10" style={{ marginRight: 8 }}>
      <path d={up ? "M5 1 L9 8 L1 8 Z" : "M5 9 L1 2 L9 2 Z"} fill={colour} />
    </svg>
  );
}

/** Sparkline path for the card. */
export function cardPath(values: number[], w: number, h: number) {
  const clean = values.filter((v) => Number.isFinite(v));
  if (clean.length < 2) return "";
  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const span = max - min || 1;
  return clean
    .map((v, i) => {
      const x = (i / (clean.length - 1)) * w;
      const y = h - ((v - min) / span) * h;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

/** Shared frame: dark ground, rule, wordmark, footer. Cards are deliberately
 *  plain data — no calls to action, no invented commentary. */
export function Card({
  eyebrow,
  children,
  footer,
}: {
  eyebrow: string;
  children: React.ReactNode;
  footer?: string;
}) {
  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        background: C.bg,
        color: C.text,
        fontFamily: "monospace",
        padding: "48px 56px",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          borderBottom: `1px solid ${C.line}`,
          paddingBottom: 18,
        }}
      >
        <div style={{ display: "flex", alignItems: "baseline", fontSize: 30, fontWeight: 700 }}>
          <span style={{ color: C.text }}>GE</span>
          <span style={{ color: C.accent }}>500</span>
        </div>
        <div style={{ fontSize: 20, color: C.faint, letterSpacing: 3 }}>
          {eyebrow.toUpperCase()}
        </div>
      </div>

      <div style={{ display: "flex", flexDirection: "column", flex: 1, paddingTop: 34 }}>
        {children}
      </div>

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          borderTop: `1px solid ${C.line}`,
          paddingTop: 16,
          fontSize: 17,
          color: C.faint,
        }}
      >
        <span>{footer ?? "Unofficial fan project · not affiliated with Jagex"}</span>
        <span>ge500</span>
      </div>
    </div>
  );
}

export function Metric({
  label,
  value,
  color,
  sub,
}: {
  label: string;
  value: string;
  color?: string;
  sub?: string;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      <span style={{ fontSize: 17, color: C.faint, letterSpacing: 2 }}>
        {label.toUpperCase()}
      </span>
      <span style={{ fontSize: 40, fontWeight: 700, color: color ?? C.text }}>
        {value}
      </span>
      {sub && <span style={{ fontSize: 17, color: C.dim }}>{sub}</span>}
    </div>
  );
}

export const OG_COLORS = C;

export async function renderCard(node: React.ReactElement) {
  return new ImageResponse(node, OG_SIZE);
}
