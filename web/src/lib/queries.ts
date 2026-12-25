import { likeEscape } from "@/lib/params";
import { num, query, queryOne } from "./db";
import type { Tier } from "./provenance";

export type SeriesPoint = {
  date: string;
  value: number;
  provenance: Tier;
  source: string;
  /** Volume-derived series only: which source panel measured the value. */
  panel?: string | null;
};

export type IndexHeader = {
  code: string;
  name: string;
  kind: string;
  sector: string | null;
  description: string | null;
  date: string;
  value: number;
  ret1d: number | null;
  ret7d: number | null;
  ret30d: number | null;
  retYtd: number | null;
  retAll: number | null;
  constituents: number | null;
  effectiveN: number | null;
  top1Weight: number | null;
  top10Weight: number | null;
  provenance: Tier;
  source: string;
  firstDate: string;
};

const ISO = (d: unknown) =>
  d instanceof Date ? d.toISOString().slice(0, 10) : String(d).slice(0, 10);

/** Latest level plus trailing returns, computed in SQL from published values. */
export async function getIndexHeader(code: string): Promise<IndexHeader | null> {
  const row = await queryOne<Record<string, unknown>>(
    `WITH idx AS (SELECT index_id, code, name, kind, sector, description
                    FROM indices WHERE code = $1),
     latest AS (SELECT v.* FROM index_values v JOIN idx USING (index_id)
                ORDER BY v.date DESC LIMIT 1),
     bounds AS (SELECT min(date) AS first_date FROM index_values
                JOIN idx USING (index_id))
     SELECT idx.code, idx.name, idx.kind, idx.sector, idx.description,
            latest.date, latest.value, latest.ret_1d, latest.constituents,
            latest.effective_n, latest.top1_weight, latest.top10_weight,
            latest.provenance, latest.source, bounds.first_date,
            (SELECT value FROM index_values v JOIN idx USING (index_id)
              WHERE v.date <= latest.date - 7 ORDER BY v.date DESC LIMIT 1) AS v7,
            (SELECT value FROM index_values v JOIN idx USING (index_id)
              WHERE v.date <= latest.date - 30 ORDER BY v.date DESC LIMIT 1) AS v30,
            (SELECT value FROM index_values v JOIN idx USING (index_id)
              WHERE v.date < date_trunc('year', latest.date)::date   -- last year's closing level
              ORDER BY v.date DESC LIMIT 1) AS vytd,
            (SELECT value FROM index_values v JOIN idx USING (index_id)
              ORDER BY v.date ASC LIMIT 1) AS vfirst
     FROM idx, latest, bounds`,
    [code]
  );
  if (!row) return null;

  const value = num(row.value) as number;
  const rel = (prior: unknown) => {
    const p = num(prior);
    return p && p !== 0 ? value / p - 1 : null;
  };

  return {
    code: String(row.code),
    name: String(row.name),
    kind: String(row.kind),
    sector: (row.sector as string) ?? null,
    description: (row.description as string) ?? null,
    date: ISO(row.date),
    value,
    ret1d: num(row.ret_1d),
    ret7d: rel(row.v7),
    ret30d: rel(row.v30),
    retYtd: rel(row.vytd),
    retAll: rel(row.vfirst),
    constituents: num(row.constituents),
    effectiveN: num(row.effective_n),
    top1Weight: num(row.top1_weight),
    top10Weight: num(row.top10_weight),
    provenance: row.provenance as Tier,
    source: String(row.source),
    firstDate: ISO(row.first_date),
  };
}

export const RANGES = {
  "30D": 30,
  "90D": 90,
  "1Y": 365,
  "5Y": 1826,
  MAX: null as number | null,
};
export type RangeKey = keyof typeof RANGES;

/** Series for charting. Downsampling happens in SQL so the wire payload stays
 *  small no matter how much history exists. */
export async function getIndexSeries(
  code: string,
  range: RangeKey = "MAX",
  maxPoints = 420
): Promise<SeriesPoint[]> {
  const days = RANGES[range];
  const rows = await query<Record<string, unknown>>(
    `WITH idx AS (SELECT index_id FROM indices WHERE code = $1),
     bounded AS (
       SELECT v.date, v.value, v.provenance, v.source
       FROM index_values v JOIN idx USING (index_id)
       WHERE $2::int IS NULL
          OR v.date >= (SELECT max(date) FROM index_values JOIN idx USING (index_id))
                        - ($2::int || ' days')::interval
       ORDER BY v.date),
     numbered AS (SELECT *, row_number() OVER (ORDER BY date) AS rn,
                         count(*) OVER () AS total FROM bounded)
     SELECT date, value, provenance, source FROM numbered
     WHERE total <= $3 OR rn % (total / $3 + 1) = 0
        OR rn = 1 OR rn = total
     ORDER BY date`,
    [code, days, maxPoints]
  );
  return rows.map((r) => ({
    date: ISO(r.date),
    value: num(r.value) as number,
    provenance: r.provenance as Tier,
    source: String(r.source),
  }));
}

/** The true first OBSERVED date for an index. The chart series is downsampled,
 *  so its first observed point is NOT the boundary and must never be labelled
 *  as one. */
export async function getObservedStart(code: string): Promise<string | null> {
  const row = await queryOne<{ d: unknown }>(
    `SELECT min(v.date) AS d FROM index_values v
     JOIN indices i USING (index_id)
     WHERE i.code = $1 AND v.provenance = 'OBSERVED'`,
    [code]
  );
  return row?.d ? ISO(row.d) : null;
}

export type SectorRow = {
  code: string;
  name: string;
  sector: string;
  slug: string;
  value: number;
  ret1d: number | null;
  ret7d: number | null;
  ret30d: number | null;
  constituents: number | null;
  spark: number[];
};

export async function getSectorBoard(): Promise<SectorRow[]> {
  const rows = await query<Record<string, unknown>>(
    `WITH latest AS (SELECT max(date) AS d FROM index_values),
     s AS (SELECT i.index_id, i.code, i.name, i.sector,
                  v.value, v.ret_1d, v.constituents, v.date
           FROM indices i
           JOIN index_values v USING (index_id)
           WHERE i.kind = 'sector' AND v.date = (SELECT d FROM latest))
     SELECT s.*,
            (SELECT value FROM index_values v2 WHERE v2.index_id = s.index_id
               AND v2.date <= s.date - 7 ORDER BY v2.date DESC LIMIT 1) AS v7,
            (SELECT value FROM index_values v2 WHERE v2.index_id = s.index_id
               AND v2.date <= s.date - 30 ORDER BY v2.date DESC LIMIT 1) AS v30,
            (SELECT array_agg(value ORDER BY date)
               FROM (SELECT date, value FROM index_values v3
                     WHERE v3.index_id = s.index_id AND v3.date > s.date - 90
                     ORDER BY date) q) AS spark
     FROM s ORDER BY s.ret_1d DESC NULLS LAST`
  );
  return rows.map((r) => {
    const value = num(r.value) as number;
    const rel = (p: unknown) => {
      const prior = num(p);
      return prior && prior !== 0 ? value / prior - 1 : null;
    };
    const sector = String(r.sector);
    return {
      code: String(r.code),
      name: String(r.name),
      sector,
      slug: sector.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""),
      value,
      ret1d: num(r.ret_1d),
      ret7d: rel(r.v7),
      ret30d: rel(r.v30),
      constituents: num(r.constituents),
      spark: ((r.spark as unknown[]) ?? []).map((v) => num(v) as number),
    };
  });
}

export type BreadthRow = {
  date: string;
  nComparable: number;
  pctUp: number | null;
  pctDown: number | null;
  pctAboveMa30: number | null;
  newHighs: number | null;
  newLows: number | null;
  breadthScore: number | null;
};

/**
 * Breadth on the newest day of GE500, or null if there is none for that day. A day with too few comparable items has
 * no breadth, and an older day's must not stand in for it.
 */
export async function getLatestBreadth(
  scope = "MARKET"
): Promise<BreadthRow | null> {
  const rows = await query<Record<string, unknown>>(
    `SELECT date, n_comparable, pct_up, pct_down, pct_above_ma30,
            new_30d_highs, new_30d_lows, breadth_score
     FROM breadth_daily WHERE scope = $1
       AND date = (SELECT max(v.date) FROM index_values v
                     JOIN indices i USING (index_id) WHERE i.code = 'GE500')`,
    [scope]
  );
  const r = rows[0];
  if (!r) return null;
  return {
    date: ISO(r.date),
    nComparable: num(r.n_comparable) as number,
    pctUp: num(r.pct_up),
    pctDown: num(r.pct_down),
    pctAboveMa30: num(r.pct_above_ma30),
    newHighs: num(r.new_30d_highs),
    newLows: num(r.new_30d_lows),
    breadthScore: num(r.breadth_score),
  };
}

export type ItemRow = {
  itemId: number;
  name: string;
  slug: string;
  sector: string | null;
  subindustry: string | null;
  price: number | null;
  ret1d: number | null;
  ret7d: number | null;
  ret30d: number | null;
  totalVolume: number | null;
  tradedValue: number | null;
  medianTv90d: number | null;
  volatility30d: number | null;
  high30d: number | null;
  low30d: number | null;
  ma7d: number | null;
  ma30d: number | null;
  inGe500: boolean;
  ge500Weight: number | null;
  ge500Rank: number | null;
  excludedReason: string | null;
  liquidityTier: string | null;
  volumeRatio30d: number | null;
  date: string;
};

const ITEM_COLUMNS = `item_id, name, slug, sector, subindustry, price, ret_1d, ret_7d,
  ret_30d, total_volume, traded_value, median_tv_90d, volatility_30d, high_30d,
  low_30d, ma_7d, ma_30d, in_ge500, ge500_weight, ge500_rank, excluded_reason,
  liquidity_tier, volume_ratio_30d, date`;

function mapItem(r: Record<string, unknown>): ItemRow {
  return {
    itemId: num(r.item_id) as number,
    name: String(r.name),
    slug: String(r.slug),
    sector: (r.sector as string) ?? null,
    subindustry: (r.subindustry as string) ?? null,
    price: num(r.price),
    ret1d: num(r.ret_1d),
    ret7d: num(r.ret_7d),
    ret30d: num(r.ret_30d),
    totalVolume: num(r.total_volume),
    tradedValue: num(r.traded_value),
    medianTv90d: num(r.median_tv_90d),
    volatility30d: num(r.volatility_30d),
    high30d: num(r.high_30d),
    low30d: num(r.low_30d),
    ma7d: num(r.ma_7d),
    ma30d: num(r.ma_30d),
    inGe500: Boolean(r.in_ge500),
    ge500Weight: num(r.ge500_weight),
    ge500Rank: num(r.ge500_rank),
    excludedReason: (r.excluded_reason as string) ?? null,
    liquidityTier: (r.liquidity_tier as string) ?? null,
    volumeRatio30d: num(r.volume_ratio_30d),
    date: ISO(r.date),
  };
}

export type ScreenKind =
  | "gainers"
  | "losers"
  | "active_value"
  | "active_volume"
  | "volatile"
  | "new_highs"
  | "new_lows"
  | "unusual";

const SCREEN_SQL: Record<ScreenKind, { where: string; order: string }> = {
  gainers: { where: "ret_1d IS NOT NULL", order: "ret_1d DESC" },
  losers: { where: "ret_1d IS NOT NULL", order: "ret_1d ASC" },
  active_value: { where: "traded_value IS NOT NULL", order: "traded_value DESC" },
  active_volume: { where: "total_volume IS NOT NULL", order: "total_volume DESC" },
  volatile: { where: "volatility_30d IS NOT NULL", order: "volatility_30d DESC" },
  new_highs: {
    // Beats the 30 days before it, as the counters in breadth_daily do
    where: `price IS NOT NULL AND price > (SELECT d.high_30d FROM daily_price_stats d
             WHERE d.item_id = item_daily_snapshot.item_id AND d.date = item_daily_snapshot.date - 1)`,
    order: "traded_value DESC NULLS LAST",
  },
  new_lows: {
    where: `price IS NOT NULL AND price < (SELECT d.low_30d FROM daily_price_stats d
             WHERE d.item_id = item_daily_snapshot.item_id AND d.date = item_daily_snapshot.date - 1)`,
    order: "traded_value DESC NULLS LAST",
  },
  unusual: {
    where: "volume_ratio_30d IS NOT NULL AND volume_ratio_30d >= 3",
    order: "volume_ratio_30d DESC",
  },
};

/** What an empty "unusual volume" list means: nothing stood out, or there is
 *  nothing to compare with yet (a ratio needs days from the same source). */
export async function unusualVolumeNote(): Promise<string> {
  const row = await queryOne<{ n: string }>(
    `SELECT count(volume_ratio_30d) AS n FROM item_daily_snapshot WHERE in_ge500`
  );
  return Number(row?.n ?? 0) > 0
    ? "No constituent traded at three times its normal volume."
    : "Normal volumes aren't known yet: too few days since the data source changed.";
}

/** Screens are restricted to index-eligible items by default: a "top gainer"
 *  drawn from untradeable junk is noise, not news. */
export async function getScreen(
  kind: ScreenKind,
  limit = 10,
  opts: { sector?: string; eligibleOnly?: boolean } = {}
): Promise<ItemRow[]> {
  const { sector, eligibleOnly = true } = opts;
  const conds = [SCREEN_SQL[kind].where];
  const params: unknown[] = [];
  if (eligibleOnly) conds.push("in_ge500");
  if (sector) {
    params.push(sector);
    conds.push(`sector = $${params.length}`);
  }
  params.push(limit);
  const rows = await query<Record<string, unknown>>(
    `SELECT ${ITEM_COLUMNS} FROM item_daily_snapshot
     WHERE ${conds.join(" AND ")}
     ORDER BY ${SCREEN_SQL[kind].order} LIMIT $${params.length}`,
    params
  );
  return rows.map(mapItem);
}

export async function getItem(itemId: number): Promise<ItemRow | null> {
  const row = await queryOne<Record<string, unknown>>(
    `SELECT ${ITEM_COLUMNS} FROM item_daily_snapshot WHERE item_id = $1`,
    [itemId]
  );
  return row ? mapItem(row) : null;
}

export type ItemMeta = {
  examine: string | null;
  members: boolean | null;
  buyLimit: number | null;
  highAlch: number | null;
  lowAlch: number | null;
  icon: string | null;
};

export async function getItemMeta(itemId: number): Promise<ItemMeta | null> {
  const row = await queryOne<Record<string, unknown>>(
    `SELECT examine, members, buy_limit, high_alch, low_alch, icon
     FROM items WHERE item_id = $1`,
    [itemId]
  );
  if (!row) return null;
  return {
    examine: (row.examine as string) ?? null,
    members: row.members === null ? null : Boolean(row.members),
    buyLimit: num(row.buy_limit),
    highAlch: num(row.high_alch),
    lowAlch: num(row.low_alch),
    icon: (row.icon as string) ?? null,
  };
}

/** Most recent /latest observation: the raw instant-buy and instant-sell prints.
 *  These are trade averages reported by the source, NOT an order-book bid/ask. */
export async function getLatestObservation(itemId: number) {
  const row = await queryOne<Record<string, unknown>>(
    `SELECT high_price, high_time, low_price, low_time, fetched_at
     FROM latest_price_snapshots WHERE item_id = $1
     ORDER BY fetched_at DESC LIMIT 1`,
    [itemId]
  );
  if (!row) return null;
  return {
    highPrice: num(row.high_price),
    highTime: row.high_time as Date | null,
    lowPrice: num(row.low_price),
    lowTime: row.low_time as Date | null,
    fetchedAt: row.fetched_at as Date,
  };
}

export type PricePoint = { date: string; value: number; volume: number | null };

export async function getItemSeries(
  itemId: number,
  days: number | null = 365,
  maxPoints = 420
): Promise<PricePoint[]> {
  const rows = await query<Record<string, unknown>>(
    `WITH bounded AS (
       SELECT date, representative_price AS value, total_volume
       FROM daily_price_stats
       WHERE item_id = $1 AND representative_price IS NOT NULL
         -- derive runs before publish: the chart ends on the day the rest of the page shows
         AND date <= coalesce((SELECT max(date) FROM item_daily_snapshot WHERE item_id = $1), 'infinity')
         AND ($2::int IS NULL OR date >= (SELECT max(date) FROM daily_price_stats
                                          WHERE item_id = $1) - ($2::int || ' days')::interval)
       ORDER BY date),
     numbered AS (SELECT *, row_number() OVER (ORDER BY date) rn,
                         count(*) OVER () total FROM bounded)
     SELECT date, value, total_volume FROM numbered
     WHERE total <= $3 OR rn % (total / $3 + 1) = 0 OR rn = 1 OR rn = total
     ORDER BY date`,
    [itemId, days, maxPoints]
  );
  return rows.map((r) => ({
    date: ISO(r.date),
    value: num(r.value) as number,
    volume: num(r.total_volume),
  }));
}

export type Constituent = {
  itemId: number;
  name: string;
  slug: string;
  sector: string | null;
  weight: number;
  rank: number;
  capped: boolean;
  ret1d: number | null;
  price: number | null;
  tradedValue: number | null;
};

export async function getConstituents(
  code: string,
  limit = 500
): Promise<Constituent[]> {
  const rows = await query<Record<string, unknown>>(
    `WITH idx AS (SELECT index_id FROM indices WHERE code = $1),
     eff AS (SELECT max(effective_date) d FROM index_constituents JOIN idx USING (index_id))
     SELECT c.item_id, c.weight, c.rank, c.capped,
            s.name, s.slug, s.sector, s.ret_1d, s.price, s.traded_value
     FROM index_constituents c
     JOIN idx USING (index_id)
     CROSS JOIN eff
     LEFT JOIN item_daily_snapshot s ON s.item_id = c.item_id
     WHERE c.effective_date = eff.d
     ORDER BY c.rank LIMIT $2`,
    [code, limit]
  );
  return rows.map((r) => ({
    itemId: num(r.item_id) as number,
    name: (r.name as string) ?? `Item ${r.item_id}`,
    slug: (r.slug as string) ?? "item",
    sector: (r.sector as string) ?? null,
    weight: num(r.weight) as number,
    rank: num(r.rank) as number,
    capped: Boolean(r.capped),
    ret1d: num(r.ret_1d),
    price: num(r.price),
    tradedValue: num(r.traded_value),
  }));
}

export async function getSectorComposition(code: string) {
  const rows = await query<Record<string, unknown>>(
    `WITH idx AS (SELECT index_id FROM indices WHERE code = $1),
     eff AS (SELECT max(effective_date) d FROM index_constituents JOIN idx USING (index_id))
     SELECT coalesce(s.sector, 'Unclassified') AS sector,
            sum(c.weight) AS weight, count(*) AS n
     FROM index_constituents c
     JOIN idx USING (index_id)
     CROSS JOIN eff
     LEFT JOIN item_daily_snapshot s ON s.item_id = c.item_id
     WHERE c.effective_date = eff.d
     GROUP BY 1 ORDER BY weight DESC`,
    [code]
  );
  return rows.map((r) => ({
    sector: String(r.sector),
    weight: num(r.weight) as number,
    count: num(r.n) as number,
  }));
}

export async function getContributors(code: string, limit = 6) {
  const rows = await query<Record<string, unknown>>(
    `WITH idx AS (SELECT index_id FROM indices WHERE code = $1),
     d AS (SELECT max(date) date FROM index_contributions JOIN idx USING (index_id))
     SELECT c.item_id, c.contribution, c.weight, s.name, s.slug, s.ret_1d, s.sector
     FROM index_contributions c
     JOIN idx USING (index_id)
     CROSS JOIN d
     LEFT JOIN item_daily_snapshot s ON s.item_id = c.item_id
     WHERE c.date = d.date
     ORDER BY c.contribution DESC`,
    [code]
  );
  const mapped = rows.map((r) => ({
    itemId: num(r.item_id) as number,
    name: (r.name as string) ?? `Item ${r.item_id}`,
    slug: (r.slug as string) ?? "item",
    sector: (r.sector as string) ?? null,
    contribution: num(r.contribution) as number,
    weight: num(r.weight) as number,
    ret1d: num(r.ret_1d),
  }));
  return {
    top: mapped.slice(0, limit),
    bottom: mapped.slice(-limit).reverse(),
  };
}

export async function searchItems(q: string, limit = 12): Promise<ItemRow[]> {
  const term = q.trim();
  if (term.length < 1) return [];
  const rows = await query<Record<string, unknown>>(
    `SELECT ${ITEM_COLUMNS} FROM item_daily_snapshot
     WHERE name ILIKE $1
     ORDER BY (lower(name) = lower($2)) DESC,
              starts_with(lower(name), lower($2)) DESC,
              median_tv_90d DESC NULLS LAST
     LIMIT $3`,
    [`%${likeEscape(term)}%`, term, limit]
  );
  return rows.map(mapItem);
}

export type MarketReport = {
  date: string;
  headline: string;
  summary: string;
  paragraphs: string[];
  facts: Record<string, unknown>;
  generator: string;
};

export async function getReport(date?: string): Promise<MarketReport | null> {
  const row = date
    ? await queryOne<Record<string, unknown>>(
        `SELECT * FROM market_reports WHERE date = $1`,
        [date]
      )
    : await queryOne<Record<string, unknown>>(
        `SELECT * FROM market_reports ORDER BY date DESC LIMIT 1`
      );
  if (!row) return null;
  const body = row.body_json as { paragraphs?: string[] };
  return {
    date: ISO(row.date),
    headline: String(row.headline),
    summary: String(row.summary),
    paragraphs: body?.paragraphs ?? [],
    facts: (row.facts_json as Record<string, unknown>) ?? {},
    generator: String(row.generator),
  };
}

export async function getReportDates(limit = 60): Promise<string[]> {
  const rows = await query<{ date: unknown }>(
    `SELECT date FROM market_reports ORDER BY date DESC LIMIT $1`,
    [limit]
  );
  return rows.map((r) => ISO(r.date));
}

/** The last `n` daily values, every one of them. Chart series are thinned out to
 *  a few hundred points, so nothing per-day may be computed from those. */
export async function getDailyValues(code: string, n: number): Promise<number[]> {
  const rows = await query<Record<string, unknown>>(
    `SELECT v.value FROM index_values v JOIN indices i USING (index_id)
     WHERE i.code = $1 ORDER BY v.date DESC LIMIT $2`,
    [code, n]
  );
  return rows.map((r) => num(r.value) as number).reverse();
}

/** Change of a macro series over the last `days` days, from the stored days
 *  themselves: against the last value on or before that date. */
export async function getMacroChange(code: string, days: number): Promise<number | null> {
  const rows = await query<Record<string, unknown>>(
    `WITH latest AS (SELECT date, value FROM macro_series
                     WHERE code = $1 ORDER BY date DESC LIMIT 1)
     SELECT latest.value AS now,
            (SELECT m.value FROM macro_series m
             WHERE m.code = $1 AND m.date <= latest.date - $2::int
             ORDER BY m.date DESC LIMIT 1) AS was
     FROM latest`,
    [code, days]
  );
  const now = num(rows[0]?.now);
  const was = num(rows[0]?.was);
  return now !== null && was !== null && was > 0 ? now / was - 1 : null;
}

export async function getMacroSeries(
  code: string,
  maxPoints = 420
): Promise<SeriesPoint[]> {
  const rows = await query<Record<string, unknown>>(
    `WITH bounded AS (SELECT date, value, provenance, source, panel FROM macro_series
                      WHERE code = $1 ORDER BY date),
     numbered AS (SELECT *, row_number() OVER (ORDER BY date) rn,
                         count(*) OVER () total FROM bounded)
     SELECT date, value, provenance, source, panel FROM numbered
     WHERE total <= $2 OR rn % (total / $2 + 1) = 0 OR rn = 1 OR rn = total
     ORDER BY date`,
    [code, maxPoints]
  );
  return rows.map((r) => ({
    date: ISO(r.date),
    value: num(r.value) as number,
    provenance: r.provenance as Tier,
    source: String(r.source),
    panel: r.panel == null ? null : String(r.panel),
  }));
}

export type SectorRef = { sector: string; code: string; slug: string };

/** Sector name -> index code, read from the database.
 *
 * The code must NEVER be re-derived in this layer: the publisher substitutes one
 * underscore per non-alphanumeric character ("Food & Potions" ->
 * "SEC_FOOD___POTIONS"), and any independent slugification here drifts from that
 * and 404s the page. The database is the single source of truth for the mapping.
 */
export async function getSectorRefs(): Promise<SectorRef[]> {
  const rows = await query<{ sector: string; code: string }>(
    `SELECT sector, code FROM indices WHERE kind = 'sector' AND sector IS NOT NULL
     ORDER BY sector`
  );
  return rows.map((r) => ({
    sector: r.sector,
    code: r.code,
    slug: r.sector.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, ""),
  }));
}

export async function getAllSectors(): Promise<string[]> {
  return (await getSectorRefs()).map((r) => r.sector);
}

export async function getIndexList() {
  return query<Record<string, unknown>>(
    `SELECT code, name, kind, sector FROM indices ORDER BY kind, name`
  );
}

/** Items with the most history, used to bound the sitemap to pages worth indexing. */
export async function getIndexableItems(limit = 2000) {
  const rows = await query<Record<string, unknown>>(
    `SELECT item_id, slug, date FROM item_daily_snapshot
     WHERE price IS NOT NULL
     ORDER BY median_tv_90d DESC NULLS LAST LIMIT $1`,
    [limit]
  );
  return rows.map((r) => ({
    itemId: num(r.item_id) as number,
    slug: String(r.slug),
    date: ISO(r.date),
  }));
}

export async function getCollectorStatus() {
  const row = await queryOne<Record<string, unknown>>(
    `SELECT (SELECT max(interval_start) FROM price_observations_hourly) AS last_hour,
            (SELECT max(fetched_at) FROM latest_price_snapshots) AS last_snapshot,
            (SELECT count(*) FROM items WHERE NOT is_stub) AS items`
  );
  return {
    lastHour: (row?.last_hour as Date) ?? null,
    lastSnapshot: (row?.last_snapshot as Date) ?? null,
    items: num(row?.items),
  };
}
