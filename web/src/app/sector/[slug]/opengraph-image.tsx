import { ImageResponse } from "next/og";
import { Card, Metric, OG_COLORS, OG_SIZE, Arrow, cardPath, pct, tone } from "@/lib/og";
import { getIndexHeader, getIndexSeries, getSectorRefs } from "@/lib/queries";

export const alt = "Sector index performance on GE500";
export const size = OG_SIZE;
export const contentType = "image/png";
export const revalidate = 900;

export default async function Image({ params }: { params: { slug: string } }) {
  const ref = (await getSectorRefs()).find((r) => r.slug === params.slug);
  const header = ref ? await getIndexHeader(ref.code) : null;
  const series = ref ? await getIndexSeries(ref.code, "1Y", 120) : [];
  const C = OG_COLORS;

  if (!header) {
    return new ImageResponse(
      (
        <Card eyebrow="sector">
          <span style={{ fontSize: 44 }}>Sector not found</span>
        </Card>
      ),
      size
    );
  }

  return new ImageResponse(
    (
      <Card eyebrow="sector index" footer={`Close ${header.date}`}>
        <div style={{ display: "flex", flexDirection: "column", width: "100%" }}>
        <div style={{ display: "flex", flexDirection: "column" }}>
          <span style={{ fontSize: 46, fontWeight: 600 }}>{header.name}</span>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 24, paddingTop: 8 }}>
            <span style={{ fontSize: 88, fontWeight: 700, lineHeight: 1.05 }}>
              {header.value.toFixed(2)}
            </span>
            <span
              style={{
                display: "flex",
                alignItems: "center",
                fontSize: 42,
                fontWeight: 700,
                color: tone(header.ret1d),
                paddingBottom: 12,
              }}
            >
              <Arrow value={header.ret1d} size={28} />{pct(header.ret1d)}
            </span>
          </div>
        </div>

        <div style={{ display: "flex", paddingTop: 8 }}>
          <svg width="1088" height="110" viewBox="0 0 1088 110">
            <path
              d={cardPath(series.map((p) => p.value), 1088, 110)}
              fill="none"
              stroke={tone(header.ret30d)}
              strokeWidth="3"
              strokeLinejoin="round"
            />
          </svg>
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", paddingTop: 22 }}>
          <Metric label="7 day" value={pct(header.ret7d)} color={tone(header.ret7d)} />
          <Metric label="30 day" value={pct(header.ret30d)} color={tone(header.ret30d)} />
          <Metric label="YTD" value={pct(header.retYtd)} color={tone(header.retYtd)} />
          <Metric
            label="Constituents"
            value={String(header.constituents ?? "—")}
            sub="index members"
          />
        </div>
        </div>
      </Card>
    ),
    size
  );
}
