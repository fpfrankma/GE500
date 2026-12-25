/** Provenance tiers, defined once and used everywhere. These strings must stay
 *  identical to the CHECK constraint in sql/004_publish.sql. */

export type Tier = "OBSERVED" | "RECONSTRUCTED" | "BACKCAST";

export const TIERS: Record<
  Tier,
  { label: string; short: string; blurb: string; tone: string }
> = {
  OBSERVED: {
    label: "Observed",
    short: "OBS",
    blurb:
      "Computed from market data this project's own collector fetched from the live feed, which it polls every hour.",
    tone: "observed",
  },
  RECONSTRUCTED: {
    label: "Reconstructed",
    short: "RECON",
    blurb:
      "Computed from a data source's own contemporaneous history using the full GE500 methodology, including traded-value weights. The item universe is today's tradeable list, so items delisted since are absent — this is history reconstructed, not history observed.",
    tone: "reconstructed",
  },
  BACKCAST: {
    label: "Backcast",
    short: "BACK",
    blurb:
      "The full methodology is NOT reconstructible for this period because trading volume was not recorded, so a substitute rule was used. Never chained onto GE500 and never presented as the same index.",
    tone: "backcast",
  },
};

export const SOURCE_LABELS: Record<string, string> = {
  wiki_collector: "GE500 collector (OSRS Wiki real-time prices)",
  wiki_timeseries: "OSRS Wiki /timeseries history",
  weirdgloop: "Weirdgloop official GE guide-price history",
  carried_forward: "No data collected that day; the previous level is repeated",
};

/** Source panels of the wiki feed (ge500/source_panels.py). Prices carry
 *  across a panel change; volumes do not, so volume figures are labelled. */
export const PANEL_LABELS: Record<string, string> = {
  runelite: "RuneLite clients",
  jagex: "all game clients",
};

export function tierOf(value: string | null | undefined): Tier {
  if (value === "OBSERVED" || value === "RECONSTRUCTED" || value === "BACKCAST") {
    return value;
  }
  return "RECONSTRUCTED";
}
