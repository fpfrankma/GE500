import { ImageResponse } from "next/og";
import { Arrow, Card, Metric, OG_COLORS, OG_SIZE, cardPath, pct, tone } from "@/lib/og";
import { getBreadth, getIndexHeader, getIndexSeries, getSectorBoard } from "@/lib/queries";

export const alt = "GE500 — Old School RuneScape market index";
export const size = OG_SIZE;
export const contentType = "image/png";
export const revalidate = 900;

export default async function Image() {
  const [ge, breadthRows, sectors, series] = await Promise.all([
    getIndexHeader("GE500"),
    getBreadth("MARKET", 3),
    getSectorBoard(),
    getIndexSeries("GE500", "1Y", 120),
  ]);

  const breadth = breadthRows.at(-1);
  const best = sectors[0];
  const worst = sectors.at(-1);
  const C = OG_COLORS;

  if (!ge) {
    return new ImageResponse(
      (
        <Card eyebrow="market">
          <span style={{ fontSize: 44 }}>No published data</span>
        </Card>
      ),
      size
    );
  }

  // Satori collapses a React fragment used as a flex child, so every level of
  // this tree is an explicit flex container with real element children.
  return new ImageResponse(
    (
      <Card eyebrow={`close ${ge.date}`}>
        <div style={{ display: "flex", flexDirection: "column", width: "100%" }}>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 28 }}>
            <div style={{ display: "flex", flexDirection: "column" }}>
              <span style={{ fontSize: 22, color: C.faint, letterSpacing: 4 }}>GE500</span>
              <span style={{ fontSize: 104, fontWeight: 700, lineHeight: 1 }}>
                {ge.value.toLocaleString("en-US", {
                  minimumFractionDigits: 2,
                  maximumFractionDigits: 2,
                })}
              </span>
            </div>
            <span
              style={{
                display: "flex",
                alignItems: "center",
                fontSize: 46,
                fontWeight: 700,
                color: tone(ge.ret1d),
                paddingBottom: 12,
              }}
            >
              <Arrow value={ge.ret1d} size={30} />
              {pct(ge.ret1d)}
            </span>
          </div>

          <div style={{ display: "flex", paddingTop: 16 }}>
            <svg width="1088" height="126" viewBox="0 0 1088 126">
              <path
                d={cardPath(series.map((p) => p.value), 1088, 126)}
                fill="none"
                stroke={tone(ge.ret30d)}
                strokeWidth="3"
                strokeLinejoin="round"
              />
            </svg>
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", paddingTop: 30 }}>
            <Metric
              label="Advancing"
              value={breadth?.pctUp != null ? `${(breadth.pctUp * 100).toFixed(0)}%` : "—"}
              color={
                breadth?.pctUp != null ? (breadth.pctUp > 0.5 ? C.up : C.down) : undefined
              }
              sub={breadth ? `of ${breadth.nComparable} constituents` : undefined}
            />
            <Metric
              label="Best sector"
              value={best ? pct(best.ret1d) : "—"}
              color={tone(best?.ret1d)}
              sub={best?.name}
            />
            <Metric
              label="Worst sector"
              value={worst ? pct(worst.ret1d) : "—"}
              color={tone(worst?.ret1d)}
              sub={worst?.name}
            />
          </div>
        </div>
      </Card>
    ),
    size
  );
}
