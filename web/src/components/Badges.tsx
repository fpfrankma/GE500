import { SOURCE_LABELS, TIERS, tierOf, type Tier } from "@/lib/provenance";

export function ProvenanceBadge({
  tier,
  source,
  compact = false,
}: {
  tier: Tier | string | null | undefined;
  source?: string | null;
  compact?: boolean;
}) {
  const t = tierOf(tier as string);
  const meta = TIERS[t];
  const sourceLabel = source ? SOURCE_LABELS[source] ?? source : null;
  return (
    <span
      className={`badge ${meta.tone}`}
      title={`${meta.label}: ${meta.blurb}${sourceLabel ? `\n\nSource: ${sourceLabel}` : ""}`}
    >
      <span className="dot" />
      {compact ? meta.short : meta.label}
    </span>
  );
}

/** Legend explaining every provenance region present in a chart. */
export function ProvenanceLegend({
  tiers,
  observedFrom,
}: {
  tiers: Tier[];
  observedFrom?: string | null;
}) {
  const unique = Array.from(new Set(tiers));
  const colour: Record<Tier, string> = {
    OBSERVED: "var(--obs)",
    RECONSTRUCTED: "var(--recon)",
    BACKCAST: "var(--back)",
  };
  return (
    <div className="legend">
      {unique.map((t) => (
        <span className="legend-item" key={t} title={TIERS[t].blurb}>
          <span
            className="legend-swatch"
            style={{
              background: colour[t],
              ...(t === "BACKCAST"
                ? { backgroundImage: "repeating-linear-gradient(90deg,currentColor 0 4px,transparent 4px 7px)" }
                : {}),
            }}
          />
          {TIERS[t].label}
          {t === "OBSERVED" && observedFrom ? ` (from ${observedFrom})` : ""}
        </span>
      ))}
      <a href="/methodology#provenance" className="legend-item">
        What do these mean?
      </a>
    </div>
  );
}

export function Tag({ children }: { children: React.ReactNode }) {
  return <span className="tag">{children}</span>;
}
