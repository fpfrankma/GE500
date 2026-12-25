import type { Tier } from "./provenance";

export type ChartPoint = { date: string; value: number; provenance?: Tier };

export type ChartGeometry = {
  width: number;
  height: number;
  pad: { top: number; right: number; bottom: number; left: number };
  min: number;
  max: number;
  x: (i: number) => number;
  y: (v: number) => number;
  points: ChartPoint[];
};

export function geometry(
  points: ChartPoint[],
  width = 960,
  height = 320,
  pad = { top: 14, right: 64, bottom: 24, left: 10 }
): ChartGeometry | null {
  const values = points.map((p) => p.value).filter((v) => Number.isFinite(v));
  if (values.length < 2) return null;
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const headroom = (max - min) * 0.08;
  min -= headroom;
  max += headroom;

  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const x = (i: number) => pad.left + (i / (points.length - 1)) * innerW;
  const y = (v: number) => pad.top + (1 - (v - min) / (max - min)) * innerH;
  return { width, height, pad, min, max, x, y, points };
}

const STRENGTH: Record<Tier, number> = { OBSERVED: 2, RECONSTRUCTED: 1, BACKCAST: 0 };

/** Split the series into consecutive runs sharing a provenance tier, so each
 *  run can be drawn in its own style. Runs overlap by one point so the line
 *  has no visual gap at a transition. The piece between two tiers belongs to the
 *  weaker one: a move into a reconstructed point wasn't observed. */
export function provenanceRuns(
  points: ChartPoint[]
): { tier: Tier; from: number; to: number }[] {
  if (points.length === 0) return [];
  const runs: { tier: Tier; from: number; to: number }[] = [];
  let start = 0;
  let current = points[0].provenance ?? "RECONSTRUCTED";
  for (let i = 1; i < points.length; i++) {
    const tier = points[i].provenance ?? current;
    if (tier !== current) {
      const at = STRENGTH[tier] < STRENGTH[current] ? i - 1 : i;
      if (at > start) runs.push({ tier: current, from: start, to: at });
      start = at;
      current = tier;
    }
  }
  runs.push({ tier: current, from: start, to: points.length - 1 });
  return runs;
}

export function linePath(g: ChartGeometry, from = 0, to?: number): string {
  const end = to ?? g.points.length - 1;
  const parts: string[] = [];
  for (let i = from; i <= end; i++) {
    const p = g.points[i];
    if (!Number.isFinite(p.value)) continue;
    parts.push(`${parts.length === 0 ? "M" : "L"}${g.x(i).toFixed(2)},${g.y(p.value).toFixed(2)}`);
  }
  return parts.join(" ");
}

export function areaPath(g: ChartGeometry, from = 0, to?: number): string {
  const end = to ?? g.points.length - 1;
  const line = linePath(g, from, end);
  if (!line) return "";
  const baseline = g.height - g.pad.bottom;
  return `${line} L${g.x(end).toFixed(2)},${baseline} L${g.x(from).toFixed(2)},${baseline} Z`;
}

/** Round tick values that sit inside [min,max]. */
export function ticks(g: ChartGeometry, count = 4): number[] {
  const span = g.max - g.min;
  const rawStep = span / count;
  const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const step = [1, 2, 2.5, 5, 10]
    .map((m) => m * magnitude)
    .find((s) => s >= rawStep) ?? magnitude * 10;
  const out: number[] = [];
  for (let v = Math.ceil(g.min / step) * step; v <= g.max; v += step) out.push(v);
  return out;
}

export function xLabels(
  points: ChartPoint[],
  count = 5
): { i: number; label: string }[] {
  if (points.length === 0) return [];
  const out: { i: number; label: string }[] = [];
  const step = Math.max(1, Math.floor((points.length - 1) / (count - 1)));
  const spanDays =
    (new Date(`${points[points.length - 1].date}T00:00:00Z`).getTime() -
      new Date(`${points[0].date}T00:00:00Z`).getTime()) /
    86400000;
  for (let i = 0; i < points.length; i += step) {
    const d = new Date(`${points[i].date}T00:00:00Z`);
    // "Mar '19" rather than "Mar 19", which reads as a day of the month.
    const label =
      spanDays > 400
        ? `${d.toLocaleDateString("en-US", { month: "short", timeZone: "UTC" })} '${String(
            d.getUTCFullYear()
          ).slice(2)}`
        : d.toLocaleDateString("en-US", {
            month: "short",
            day: spanDays <= 120 ? "numeric" : undefined,
            timeZone: "UTC",
          });
    out.push({ i, label });
  }
  return out;
}

/** Compact sparkline path on a fixed viewBox. */
export function sparkPath(values: number[], width = 88, height = 24): string {
  const clean = values.filter((v) => Number.isFinite(v));
  if (clean.length < 2) return "";
  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const span = max - min || 1;
  return clean
    .map((v, i) => {
      const x = (i / (clean.length - 1)) * width;
      const y = height - ((v - min) / span) * height;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}
