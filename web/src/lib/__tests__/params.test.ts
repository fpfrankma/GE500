import { describe, expect, it } from "vitest";
import { provenanceRuns } from "@/lib/chart";
import { isDate, likeEscape, parseItemId, searchTerm } from "@/lib/params";

describe("addresses", () => {
  it("reads the item id, and only one the database can hold", () => {
    expect(parseItemId("4151-abyssal-whip")).toBe(4151);
    expect(parseItemId("4151")).toBe(4151);
    expect(parseItemId("2147483647-x")).toBe(2147483647);
    for (const bad of ["2147483648-x", "99999999999999999999", "0-x", "4151x", "-1", "", "whip"])
      expect(parseItemId(bad)).toBeNull();
  });

  it("knows which days exist", () => {
    for (const good of ["2026-12-25", "2024-02-29"]) expect(isDate(good)).toBe(true);
    for (const bad of ["2026-02-30", "2025-02-29", "2026-13-01", "0000-01-01", "2026-1-1", "x", "2026-12-25x"])
      expect(isDate(bad)).toBe(false);
  });
});

describe("search terms", () => {
  it("drops control characters", () => {
    expect(searchTerm(" whip\u0000\n")).toBe("whip");
    expect(searchTerm("\u0000\u0000")).toBe("");
    expect(searchTerm("x".repeat(100))).toHaveLength(64);
  });

  it("means the characters that were typed", () => {
    expect(likeEscape("100%_a\\b")).toBe("100\\%\\_a\\\\b");
    expect(likeEscape("Ava's assembler (l)")).toBe("Ava's assembler (l)");
  });
});

describe("provenanceRuns", () => {
  const runs = (tiers: string) =>
    provenanceRuns(
      [...tiers].map((t, i) => ({
        date: `2026-01-${String(i + 1).padStart(2, "0")}`,
        value: 1,
        provenance: ({ O: "OBSERVED", R: "RECONSTRUCTED", B: "BACKCAST" } as const)[t as "O" | "R" | "B"],
      }))
    ).map((r) => `${r.tier[0]}${r.from}-${r.to}`);

  it("draws the way into a weaker point as the weaker tier", () => {
    expect(runs("RRROO")).toEqual(["R0-3", "O3-4"]);
    expect(runs("OOOR")).toEqual(["O0-2", "R2-3"]);
    expect(runs("BBRRO")).toEqual(["B0-2", "R2-4", "O4-4"]); // marks where the observed part begins
    expect(runs("RRB")).toEqual(["R0-1", "B1-2"]);
  });

  it("covers every piece of the line once", () => {
    for (const tiers of ["RRROO", "OROROO", "OOROO", "RBORB", "O", "RO", "OR", "BBRRO"]) {
      const pieces = runs(tiers).map((r) => r.slice(1).split("-").map(Number));
      const steps = pieces.flatMap(([a, b]) => Array.from({ length: b - a }, (_, i) => a + i));
      expect(steps).toEqual(Array.from({ length: tiers.length - 1 }, (_, i) => i));
    }
  });
});
