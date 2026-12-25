import { Pool, types } from "pg";

// A SQL `date` has no time zone. By default pg turns it into midnight on this server's clock, which is the day before
// in UTC anywhere east of it. Keep the text the database sends: "2026-12-25".
types.setTypeParser(types.builtins.DATE, (value) => value);

/**
 * Single pooled connection shared across the server runtime. In development
 * Next.js reloads modules on every edit, so the pool is stashed on globalThis
 * to avoid leaking a new pool per reload.
 */
const globalForDb = globalThis as unknown as { ge500Pool?: Pool };

function createPool(): Pool {
  const connectionString =
    process.env.GE500_DATABASE_URL ?? process.env.DATABASE_URL;
  if (!connectionString) {
    throw new Error(
      "GE500_DATABASE_URL is not set. Copy web/.env.local.example to web/.env.local."
    );
  }
  return new Pool({
    connectionString,
    max: 8,
    idleTimeoutMillis: 30_000,
    connectionTimeoutMillis: 8_000,
    // Every timestamp in this database is UTC; keep the session honest.
    options: "-c TimeZone=UTC",
  });
}

export function pool(): Pool {
  if (!globalForDb.ge500Pool) globalForDb.ge500Pool = createPool();
  return globalForDb.ge500Pool;
}

export async function query<T = Record<string, unknown>>(
  text: string,
  params: unknown[] = []
): Promise<T[]> {
  const result = await pool().query(text, params as never[]);
  return result.rows as T[];
}

export async function queryOne<T = Record<string, unknown>>(
  text: string,
  params: unknown[] = []
): Promise<T | null> {
  const rows = await query<T>(text, params);
  return rows.length > 0 ? rows[0] : null;
}

/** Postgres numerics arrive as strings; coerce to number|null without lying. */
export function num(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? n : null;
}
