import {
  areaPath,
  geometry,
  linePath,
  provenanceRuns,
  sparkPath,
  ticks,
  xLabels,
  type ChartPoint,
} from "@/lib/chart";
import type { Tier } from "@/lib/provenance";

const TIER_STROKE: Record<Tier, string> = {
  OBSERVED: "var(--obs)",
  RECONSTRUCTED: "var(--recon)",
  BACKCAST: "var(--back)",
};

/**
 * Server-rendered SVG line chart. No charting library and no client JavaScript:
 * the series arrives already downsampled from SQL, and each provenance region
 * is drawn in its own colour so a reconstructed period can never be mistaken
 * for an observed one.
 */
export function LineChart({
  points,
  height = 320,
  width = 1000,
  valueFormat = (v: number) => v.toFixed(2),
  showProvenance = true,
  accent,
}: {
  points: ChartPoint[];
  height?: number;
  width?: number;
  valueFormat?: (v: number) => string;
  showProvenance?: boolean;
  accent?: string;
}) {
  const g = geometry(points, width, height);
  if (!g) {
    return (
      <div className="panel-body faint small">Not enough data to draw a chart.</div>
    );
  }
  const runs = showProvenance
    ? provenanceRuns(points)
    : [{ tier: "OBSERVED" as Tier, from: 0, to: points.length - 1 }];
  const yTicks = ticks(g);
  const xs = xLabels(points);
  const boundaries = runs.slice(1).map((r) => r.from);
  const gradientId = `fill-${Math.abs(
    points.length * 31 + Math.round(points[0].value)
  )}`;

  return (
    <div className="chart-wrap">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Chart from ${points[0].date} to ${points[points.length - 1].date}`}
      >
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={accent ?? "var(--recon)"} stopOpacity="0.18" />
            <stop offset="100%" stopColor={accent ?? "var(--recon)"} stopOpacity="0" />
          </linearGradient>
        </defs>

        {yTicks.map((t) => (
          <g key={t}>
            <line
              x1={g.pad.left}
              x2={width - g.pad.right}
              y1={g.y(t)}
              y2={g.y(t)}
              stroke="var(--line)"
              strokeWidth="1"
            />
            <text
              x={width - g.pad.right + 8}
              y={g.y(t) + 3.5}
              fill="var(--text-faint)"
              fontSize="10.5"
              fontFamily="var(--mono)"
            >
              {valueFormat(t)}
            </text>
          </g>
        ))}

        {xs.map(({ i, label }) => (
          <text
            key={i}
            x={g.x(i)}
            y={height - 7}
            fill="var(--text-faint)"
            fontSize="10.5"
            fontFamily="var(--mono)"
            textAnchor={i === 0 ? "start" : "middle"}
          >
            {label}
          </text>
        ))}

        <path
          d={areaPath(g)}
          fill={`url(#${gradientId})`}
          stroke="none"
        />

        {runs.map((run) => (
          <path
            key={`${run.tier}-${run.from}`}
            d={linePath(g, run.from, run.to)}
            fill="none"
            stroke={accent ?? TIER_STROKE[run.tier]}
            strokeWidth="1.6"
            strokeLinejoin="round"
            strokeLinecap="round"
            strokeDasharray={run.tier === "BACKCAST" ? "4 3" : undefined}
          />
        ))}

        {showProvenance &&
          boundaries.map((i) => (
            <g key={`b-${i}`}>
              <line
                x1={g.x(i)}
                x2={g.x(i)}
                y1={g.pad.top}
                y2={height - g.pad.bottom}
                stroke="var(--line-strong)"
                strokeWidth="1"
                strokeDasharray="3 3"
              />
            </g>
          ))}
      </svg>
    </div>
  );
}

/**
 * Two or more series drawn on ONE shared y-scale. Overlaying independently
 * scaled charts would make any comparison meaningless, so the scale is computed
 * across every series together.
 */
export function MultiLineChart({
  series,
  height = 300,
  width = 1000,
  valueFormat = (v: number) => v.toFixed(0),
}: {
  series: { label: string; colour: string; points: ChartPoint[] }[];
  height?: number;
  width?: number;
  valueFormat?: (v: number) => string;
}) {
  // x is derived from the LONGEST series (so a line spans the full width), while
  // the y-scale spans EVERY series (so the comparison is honest). Building the
  // geometry from the concatenated array would make x divide by the combined
  // length and squash each line into a fraction of the plot.
  const longest = series.reduce(
    (a, b) => (b.points.length > a.points.length ? b : a),
    series[0]
  );
  const base = geometry(longest?.points ?? [], width, height);
  if (!base || (series[0]?.points.length ?? 0) < 2) {
    return <div className="panel-body faint small">Not enough data to compare.</div>;
  }
  const allValues = series
    .flatMap((s) => s.points.map((p) => p.value))
    .filter((v) => Number.isFinite(v));
  let min = Math.min(...allValues);
  let max = Math.max(...allValues);
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const headroom = (max - min) * 0.08;
  min -= headroom;
  max += headroom;
  const innerH = height - base.pad.top - base.pad.bottom;
  const g = {
    ...base,
    min,
    max,
    y: (v: number) => base.pad.top + (1 - (v - min) / (max - min)) * innerH,
  };
  const yTicks = ticks(g);
  const xs = xLabels(longest.points);

  return (
    <div className="chart-wrap">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Comparison chart">
        {yTicks.map((t) => (
          <g key={t}>
            <line
              x1={g.pad.left}
              x2={width - g.pad.right}
              y1={g.y(t)}
              y2={g.y(t)}
              stroke="var(--line)"
              strokeWidth="1"
            />
            <text
              x={width - g.pad.right + 8}
              y={g.y(t) + 3.5}
              fill="var(--text-faint)"
              fontSize="10.5"
              fontFamily="var(--mono)"
            >
              {valueFormat(t)}
            </text>
          </g>
        ))}
        {xs.map(({ i, label }) => (
          <text
            key={i}
            x={g.x(i)}
            y={height - 7}
            fill="var(--text-faint)"
            fontSize="10.5"
            fontFamily="var(--mono)"
            textAnchor={i === 0 ? "start" : "middle"}
          >
            {label}
          </text>
        ))}
        {series.map((s) => (
          <path
            key={s.label}
            d={linePath({ ...g, points: s.points }, 0, s.points.length - 1)}
            fill="none"
            stroke={s.colour}
            strokeWidth="1.7"
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        ))}
      </svg>
    </div>
  );
}

export function Sparkline({
  values,
  tone = "flat",
  width = 88,
  height = 24,
}: {
  values: number[];
  tone?: string;
  width?: number;
  height?: number;
}) {
  const d = sparkPath(values, width, height);
  if (!d) return <span className="faint tiny">—</span>;
  const stroke =
    tone === "up" ? "var(--up)" : tone === "down" ? "var(--down)" : "var(--flat)";
  return (
    <svg
      className="spark"
      viewBox={`0 0 ${width} ${height}`}
      width={width}
      height={height}
      aria-hidden="true"
    >
      <path d={d} fill="none" stroke={stroke} strokeWidth="1.3" strokeLinejoin="round" />
    </svg>
  );
}

/** Horizontal bar for weight/composition displays. */
export function WeightBar({ value, max = 1 }: { value: number; max?: number }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="bar" aria-hidden="true">
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}
