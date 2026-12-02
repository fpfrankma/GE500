import type { MetadataRoute } from "next";
import { sectorSlug } from "@/lib/format";
import { getAllSectors, getIndexableItems, getReportDates } from "@/lib/queries";

export const revalidate = 3600;

const BASE = process.env.GE500_SITE_URL ?? "http://localhost:3000";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const [sectors, items, reports] = await Promise.all([
    getAllSectors(),
    // Bound the sitemap to items with enough liquidity to be worth indexing;
    // 4,600 thin pages would dilute rather than help.
    getIndexableItems(1500),
    getReportDates(120),
  ]);

  const now = new Date();
  const staticRoutes: MetadataRoute.Sitemap = (
    [
      { url: `${BASE}/`, changeFrequency: "hourly", priority: 1 },
      { url: `${BASE}/markets`, changeFrequency: "hourly", priority: 0.9 },
      { url: `${BASE}/indices/ge500`, changeFrequency: "daily", priority: 0.9 },
      { url: `${BASE}/indices/ge500-equal`, changeFrequency: "daily", priority: 0.8 },
      { url: `${BASE}/macro/bond`, changeFrequency: "daily", priority: 0.7 },
      { url: `${BASE}/news`, changeFrequency: "daily", priority: 0.8 },
      { url: `${BASE}/methodology`, changeFrequency: "monthly", priority: 0.7 },
      { url: `${BASE}/about`, changeFrequency: "monthly", priority: 0.5 },
    ] as const
  ).map((r) => ({ ...r, lastModified: now }));

  return [
    ...staticRoutes,
    ...sectors.map((s) => ({
      url: `${BASE}/sector/${sectorSlug(s)}`,
      lastModified: now,
      changeFrequency: "daily" as const,
      priority: 0.7,
    })),
    ...items.map((i) => ({
      url: `${BASE}/item/${i.itemId}-${i.slug}`,
      lastModified: new Date(`${i.date}T00:00:00Z`),
      changeFrequency: "daily" as const,
      priority: 0.6,
    })),
    ...reports.map((d) => ({
      url: `${BASE}/news/${d}`,
      lastModified: new Date(`${d}T00:00:00Z`),
      changeFrequency: "never" as const,
      priority: 0.4,
    })),
  ];
}
