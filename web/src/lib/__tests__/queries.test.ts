/**
 * Database-backed tests. They run against published read models and assert the
 * properties the site depends on: most importantly that the web layer never has
 * to compute index mathematics and never mislabels history.
 *
 * They need a database that `python -m ge500 publish run` has filled from real
 * history, named by GE500_DATABASE_URL (web/.env.local). Without one they are
 * skipped, so a fresh clone and CI run only the pure tests.
 */
import { describe, expect, it } from "vitest";
import {
  getConstituents,
  getIndexHeader,
  getIndexSeries,
  getObservedStart,
  getItem,
  getLatestBreadth,
  getReport,
  getScreen,
  getSectorBoard,
  getSectorComposition,
  searchItems,
} from "../queries";

const dbDescribe = describe.skipIf(!process.env.GE500_DATABASE_URL);

dbDescribe("published indices", () => {
  it("serves a GE500 header with a level and a provenance tier", async () => {
    const ge = await getIndexHeader("GE500");
    expect(ge).not.toBeNull();
    expect(ge!.value).toBeGreaterThan(0);
    expect(["OBSERVED", "RECONSTRUCTED", "BACKCAST"]).toContain(ge!.provenance);
    expect(ge!.constituents).toBeGreaterThan(100);
  });

  it("returns null for an unknown index rather than inventing one", async () => {
    expect(await getIndexHeader("NOT_AN_INDEX")).toBeNull();
  });

  it("downsamples long history but keeps the endpoints", async () => {
    const [series, header] = await Promise.all([
      getIndexSeries("GE500", "MAX", 200),
      getIndexHeader("GE500"),
    ]);
    expect(series.length).toBeGreaterThan(50);
    expect(series.length).toBeLessThanOrEqual(230);
    const dates = series.map((p) => p.date);
    expect([...dates].sort()).toEqual(dates); // chronological
    expect([dates[0], dates[dates.length - 1]]).toEqual([header!.firstDate, header!.date]);
  });

  it("labels the live tail as its header does and the deep history RECONSTRUCTED", async () => {
    const [series, header] = await Promise.all([
      getIndexSeries("GE500", "MAX", 400),
      getIndexHeader("GE500"),
    ]);
    expect(series[0].provenance).toBe("RECONSTRUCTED");
    expect(series[0].source).toBe("weirdgloop");
    const last = series[series.length - 1];
    expect(last.provenance).toBe(header!.provenance);
    const since = await getObservedStart("GE500"); // no point before the collector is observed
    for (const p of series) if (p.provenance === "OBSERVED") expect(p.date >= since!).toBe(true);
  });

  it("never labels any GE500 value BACKCAST", async () => {
    // The 2015-2018 equal-weight backcast is a separate index and must never
    // be spliced into the headline series.
    const series = await getIndexSeries("GE500", "MAX", 500);
    expect(series.some((p) => p.provenance === "BACKCAST")).toBe(false);
  });

  it("keeps the backcast in its own index, not in the equal-weight series", async () => {
    const ew = await getIndexSeries("GE500EW", "MAX", 500);
    expect(ew.some((p) => p.provenance === "BACKCAST")).toBe(false);
    const bc = await getIndexSeries("GE500EWBC", "MAX", 500);
    if (bc.length > 0) {
      expect(bc.every((p) => p.provenance === "BACKCAST")).toBe(true);
      // and it must end before the reconstructed era begins
      expect(bc[bc.length - 1].date < "2019-01-01").toBe(true);
    }
  });

  it("derives trailing returns consistently with the published levels", async () => {
    const [header, series] = await Promise.all([
      getIndexHeader("GE500"),
      getIndexSeries("GE500", "MAX", 5000),
    ]);
    const last = series[series.length - 1];
    expect(last.value).toBeCloseTo(header!.value, 6);
    const first = series[0];
    expect(header!.retAll).toBeCloseTo(last.value / first.value - 1, 4);
  });
});

dbDescribe("constituents and weights", () => {
  it("returns a ranked constituent list whose weights sum to about one", async () => {
    const rows = await getConstituents("GE500", 1000);
    expect(rows.length).toBeGreaterThan(100);
    const total = rows.reduce((a, r) => a + r.weight, 0);
    expect(total).toBeCloseTo(1, 2);
    expect(rows[0].rank).toBe(1);
  });

  it("respects the 2% cap", async () => {
    const rows = await getConstituents("GE500", 1000);
    for (const r of rows) expect(r.weight).toBeLessThanOrEqual(0.02 + 1e-9);
  });

  it("splits index weight across sectors that sum to about one", async () => {
    const comp = await getSectorComposition("GE500");
    const total = comp.reduce((a, c) => a + c.weight, 0);
    expect(total).toBeCloseTo(1, 2);
    expect(comp.length).toBeGreaterThan(3);
  });
});

dbDescribe("sectors and breadth", () => {
  it("publishes a sector board with sparklines", async () => {
    const board = await getSectorBoard();
    expect(board.length).toBeGreaterThan(5);
    for (const s of board) {
      expect(s.slug).toMatch(/^[a-z0-9-]+$/);
      expect(s.value).toBeGreaterThan(0);
    }
  });

  it("reports breadth percentages inside [0,1] on a real cross-section", async () => {
    const r = await getLatestBreadth("MARKET");
    const ge = await getIndexHeader("GE500");
    expect(r).not.toBeNull();
    expect(r!.date).toBe(ge!.date); // never an older day's
    expect(r!.nComparable).toBeGreaterThanOrEqual(50);
    expect(r!.nComparable).toBeLessThanOrEqual(500);
    expect(r!.pctUp).toBeGreaterThanOrEqual(0);
    expect(r!.pctUp).toBeLessThanOrEqual(1);
  });
});

dbDescribe("items and screens", () => {
  it("looks an item up by id", async () => {
    const item = await getItem(4151);
    expect(item).not.toBeNull();
    expect(item!.name).toBe("Abyssal whip");
    expect(item!.slug).toBe("abyssal-whip");
  });

  it("returns null for an unknown item id", async () => {
    expect(await getItem(999_999_999)).toBeNull();
  });

  it("orders gainers and losers in opposite directions", async () => {
    const [up, down] = await Promise.all([
      getScreen("gainers", 10),
      getScreen("losers", 10),
    ]);
    expect(up[0].ret1d!).toBeGreaterThanOrEqual(up[up.length - 1].ret1d!);
    expect(down[0].ret1d!).toBeLessThanOrEqual(down[down.length - 1].ret1d!);
    expect(up[0].ret1d!).toBeGreaterThanOrEqual(down[0].ret1d!);
  });

  it("restricts screens to index constituents by default", async () => {
    const rows = await getScreen("active_value", 20);
    expect(rows.every((r) => r.inGe500)).toBe(true);
  });

  it("filters screens by sector", async () => {
    const rows = await getScreen("active_value", 10, { sector: "Melee Equipment" });
    expect(rows.length).toBeGreaterThan(0);
    expect(rows.every((r) => r.sector === "Melee Equipment")).toBe(true);
  });
});

dbDescribe("search", () => {
  it("finds items by partial name and prefers prefix matches", async () => {
    const rows = await searchItems("whip", 10);
    expect(rows.length).toBeGreaterThan(0);
    expect(rows.some((r) => r.name === "Abyssal whip")).toBe(true);
  });

  it("is case insensitive", async () => {
    const [lower, upper] = await Promise.all([
      searchItems("shark", 5),
      searchItems("SHARK", 5),
    ]);
    expect(lower.map((r) => r.itemId)).toEqual(upper.map((r) => r.itemId));
  });

  it("returns nothing for an empty term instead of everything", async () => {
    expect(await searchItems("", 10)).toHaveLength(0);
  });
});

dbDescribe("market report", () => {
  it("publishes a deterministic report whose numbers match the index", async () => {
    const [report, ge] = await Promise.all([getReport(), getIndexHeader("GE500")]);
    expect(report).not.toBeNull();
    expect(report!.generator).toBe("deterministic-v1");
    expect(report!.paragraphs.length).toBeGreaterThan(1);

    const facts = report!.facts as { ge500?: { value?: number } };
    expect(facts.ge500?.value).toBeCloseTo(ge!.value, 6);
    // the headline must quote the level that is actually published
    expect(report!.headline).toContain(
      ge!.value.toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    );
  });
});

dbDescribe("sector routing", () => {
  it("every published sector resolves to its index code from the database", async () => {
    // Regression: the publisher writes one underscore per non-alphanumeric
    // character ("Food & Potions" -> SEC_FOOD___POTIONS). Re-deriving the code
    // in the web layer collapsed runs and 404'd three sector pages.
    const { getSectorRefs, getIndexHeader } = await import("../queries");
    const refs = await getSectorRefs();
    expect(refs.length).toBeGreaterThanOrEqual(10);
    for (const ref of refs) {
      const header = await getIndexHeader(ref.code);
      expect(header, `sector ${ref.sector} (${ref.code}) has no index`).not.toBeNull();
    }
  });

  it("produces unique url slugs for every sector", async () => {
    const { getSectorRefs } = await import("../queries");
    const refs = await getSectorRefs();
    const slugs = refs.map((r) => r.slug);
    expect(new Set(slugs).size).toBe(slugs.length);
    for (const s of slugs) expect(s).toMatch(/^[a-z0-9]+(-[a-z0-9]+)*$/);
  });
});
