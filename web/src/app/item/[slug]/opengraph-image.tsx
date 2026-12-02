import { ImageResponse } from "next/og";
import { Card, Metric, OG_COLORS, OG_SIZE, Arrow, cardPath, pct, tone } from "@/lib/og";
import { getItem, getItemSeries } from "@/lib/queries";

export const alt = "Item price and history on GE500";
export const size = OG_SIZE;
export const contentType = "image/png";
export const revalidate = 900;

export default async function Image({ params }: { params: { slug: string } }) {
  const id = Number(/^(\d+)/.exec(params.slug)?.[1] ?? NaN);
  const item = Number.isFinite(id) ? await getItem(id) : null;
  const series = Number.isFinite(id) ? await getItemSeries(id, 180, 120) : [];
  const C = OG_COLORS;

  if (!item) {
    return new ImageResponse(
      (
        <Card eyebrow="item">
          <span style={{ fontSize: 44 }}>Item not found</span>
        </Card>
      ),
      size
    );
  }

  return new ImageResponse(
    (
      <Card eyebrow={item.sector ?? "item"} footer={`Data as of ${item.date}`}>
        <div style={{ display: "flex", flexDirection: "column", width: "100%" }}>
        <div style={{ display: "flex", flexDirection: "column" }}>
          <span style={{ fontSize: 44, fontWeight: 600, color: C.text }}>
            {item.name}
          </span>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 24, paddingTop: 10 }}>
            <span style={{ fontSize: 84, fontWeight: 700, lineHeight: 1.05 }}>
              {item.price === null
                ? "—"
                : Math.round(item.price).toLocaleString("en-US")}
              <span style={{ fontSize: 34, color: C.faint }}> gp</span>
            </span>
            <span
              style={{
                display: "flex",
                alignItems: "center",
                fontSize: 40,
                fontWeight: 700,
                color: tone(item.ret1d),
                paddingBottom: 12,
              }}
            >
              <Arrow value={item.ret1d} size={28} />{pct(item.ret1d)}
            </span>
          </div>
        </div>

        <div style={{ display: "flex", paddingTop: 8 }}>
          <svg width="1088" height="110" viewBox="0 0 1088 110">
            <path
              d={cardPath(series.map((p) => p.value), 1088, 110)}
              fill="none"
              stroke={tone(item.ret30d)}
              strokeWidth="3"
              strokeLinejoin="round"
            />
          </svg>
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", paddingTop: 22 }}>
          <Metric label="7 day" value={pct(item.ret7d)} color={tone(item.ret7d)} />
          <Metric label="30 day" value={pct(item.ret30d)} color={tone(item.ret30d)} />
          <Metric
            label="Traded value"
            value={
              item.tradedValue === null
                ? "—"
                : `${(item.tradedValue / 1e9).toFixed(2)}B`
            }
            sub="gp today"
          />
          <Metric
            label="GE500"
            value={item.inGe500 ? `#${item.ge500Rank}` : "—"}
            sub={
              item.inGe500 && item.ge500Weight
                ? `${(item.ge500Weight * 100).toFixed(2)}% weight`
                : "not a constituent"
            }
          />
        </div>
        </div>
      </Card>
    ),
    size
  );
}
