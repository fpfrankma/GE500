/** Presentation helpers. No market mathematics happens here — every number
 *  rendered by the site is computed by the Python analytics layer and read
 *  from the database. These functions only decide how digits look. */

export function fmtIndex(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function fmtPct(
  value: number | null | undefined,
  digits = 2,
  withSign = true
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const pct = value * 100;
  const sign = withSign && pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(digits)}%`;
}

/** Absolute index points, e.g. "+17.81". */
export function fmtPoints(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}`;
}

/** gp with magnitude suffix: 1_234_567_890 -> "1.23B". */
export function fmtGp(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  const units: [number, string][] = [
    [1e12, "T"],
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "K"],
  ];
  for (const [div, suffix] of units) {
    if (abs >= div) return `${(value / div).toFixed(digits)}${suffix}`;
  }
  return Math.round(value).toLocaleString("en-US");
}

/** Exact gp with thousands separators, for item prices. */
export function fmtGpExact(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return Math.round(value).toLocaleString("en-US");
}

export function fmtInt(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return Math.round(value).toLocaleString("en-US");
}

export function fmtDate(value: string | Date): string {
  const d = typeof value === "string" ? new Date(`${value}T00:00:00Z`) : value;
  return d.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

export function fmtDateLong(value: string | Date): string {
  const d = typeof value === "string" ? new Date(`${value}T00:00:00Z`) : value;
  return d.toLocaleDateString("en-US", {
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric",
    timeZone: "UTC",
  });
}

/** CSS class for a signed value: up / down / flat. */
export function toneOf(value: number | null | undefined, epsilon = 0.00005): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "flat";
  if (value > epsilon) return "up";
  if (value < -epsilon) return "down";
  return "flat";
}

export function itemHref(itemId: number, slug: string): string {
  return `/item/${itemId}-${slug}`;
}

export function sectorSlug(sector: string): string {
  return sector
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}
