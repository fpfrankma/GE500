import { describe, expect, it } from "vitest";
import {
  fmtGp,
  fmtGpExact,
  fmtIndex,
  fmtPct,
  fmtPoints,
  itemHref,
  sectorSlug,
  toneOf,
} from "../format";
import { geometry, linePath, provenanceRuns, sparkPath, ticks } from "../chart";
import { TIERS, tierOf } from "../provenance";

describe("number formatting", () => {
  it("formats index levels with two decimals", () => {
    expect(fmtIndex(712.7123)).toBe("712.71");
    expect(fmtIndex(1284.6)).toBe("1,284.60");
  });

  it("never renders a missing value as zero", () => {
    for (const fn of [fmtIndex, fmtGp, fmtGpExact, fmtPoints]) {
      expect(fn(null)).toBe("—");
      expect(fn(undefined)).toBe("—");
      expect(fn(Number.NaN)).toBe("—");
    }
    expect(fmtPct(null)).toBe("—");
  });

  it("signs percentages and points correctly", () => {
    expect(fmtPct(0.0142)).toBe("+1.42%");
    expect(fmtPct(-0.0142)).toBe("-1.42%");
    expect(fmtPct(0.0142, 2, false)).toBe("1.42%");
    expect(fmtPoints(17.81)).toBe("+17.81");
    expect(fmtPoints(-1.08)).toBe("-1.08");
  });

  it("abbreviates gp by magnitude", () => {
    expect(fmtGp(416_920_000_000)).toBe("416.92B");
    expect(fmtGp(3_640_000_000_000, 2)).toBe("3.64T");
    expect(fmtGp(2_827_000_000)).toBe("2.83B");
    expect(fmtGp(950)).toBe("950");
  });

  it("assigns tone from sign", () => {
    expect(toneOf(0.01)).toBe("up");
    expect(toneOf(-0.01)).toBe("down");
    expect(toneOf(0)).toBe("flat");
    expect(toneOf(null)).toBe("flat");
    // a rounding-level move is flat, not a fake gain
    expect(toneOf(0.000001)).toBe("flat");
  });

  it("builds stable urls", () => {
    expect(itemHref(4151, "abyssal-whip")).toBe("/item/4151-abyssal-whip");
    expect(sectorSlug("Runes, Ammunition & Charges")).toBe("runes-ammunition-charges");
    expect(sectorSlug("Melee Equipment")).toBe("melee-equipment");
  });
});

describe("provenance", () => {
  it("defines all three tiers with explanations", () => {
    for (const tier of ["OBSERVED", "RECONSTRUCTED", "BACKCAST"] as const) {
      expect(TIERS[tier].label).toBeTruthy();
      expect(TIERS[tier].blurb.length).toBeGreaterThan(40);
    }
  });

  it("says backcast is never chained onto the headline index", () => {
    expect(TIERS.BACKCAST.blurb.toLowerCase()).toContain("never chained");
  });

  it("falls back to reconstructed rather than claiming observation", () => {
    expect(tierOf("nonsense")).toBe("RECONSTRUCTED");
    expect(tierOf(null)).toBe("RECONSTRUCTED");
    expect(tierOf("OBSERVED")).toBe("OBSERVED");
  });
});

describe("chart geometry", () => {
  const points = [
    { date: "2026-01-01", value: 100, provenance: "RECONSTRUCTED" as const },
    { date: "2026-01-02", value: 110, provenance: "RECONSTRUCTED" as const },
    { date: "2026-01-03", value: 105, provenance: "OBSERVED" as const },
    { date: "2026-01-04", value: 115, provenance: "OBSERVED" as const },
  ];

  it("maps the series across the full plot width", () => {
    const g = geometry(points, 1000, 300);
    expect(g).not.toBeNull();
    expect(g!.x(0)).toBeCloseTo(g!.pad.left);
    expect(g!.x(points.length - 1)).toBeCloseTo(1000 - g!.pad.right);
  });

  it("inverts the y axis so higher values sit higher", () => {
    const g = geometry(points, 1000, 300)!;
    expect(g.y(g.max)).toBeLessThan(g.y(g.min));
  });

  it("splits the series into provenance runs without gaps", () => {
    const runs = provenanceRuns(points);
    expect(runs).toHaveLength(2);
    expect(runs[0].tier).toBe("RECONSTRUCTED");
    expect(runs[1].tier).toBe("OBSERVED");
    // runs must be contiguous: the second starts where the first ends
    expect(runs[1].from).toBe(runs[0].to);
  });

  it("keeps a single-tier series as one run", () => {
    const flat = points.map((p) => ({ ...p, provenance: "OBSERVED" as const }));
    expect(provenanceRuns(flat)).toHaveLength(1);
  });

  it("refuses to draw fewer than two points", () => {
    expect(geometry([{ date: "2026-01-01", value: 1 }], 100, 50)).toBeNull();
    expect(sparkPath([5])).toBe("");
  });

  it("emits a path only for the requested run", () => {
    const g = geometry(points, 1000, 300)!;
    const whole = linePath(g);
    const partial = linePath(g, 2, 3);
    expect(whole.split("L")).toHaveLength(4);
    expect(partial.split("L")).toHaveLength(2);
  });

  it("places ticks inside the value range", () => {
    const g = geometry(points, 1000, 300)!;
    for (const t of ticks(g)) {
      expect(t).toBeGreaterThanOrEqual(g.min);
      expect(t).toBeLessThanOrEqual(g.max);
    }
  });
});
