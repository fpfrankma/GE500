import { NextResponse } from "next/server";
import { searchTerm } from "@/lib/params";
import { searchItems } from "@/lib/queries";

export const revalidate = 300;

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const q = searchTerm(searchParams.get("q") ?? "");
  if (q.length < 2) {
    return NextResponse.json({ results: [] });
  }
  const items = await searchItems(q, 12);
  return NextResponse.json(
    {
      results: items.map((i) => ({
        itemId: i.itemId,
        name: i.name,
        slug: i.slug,
        sector: i.sector,
        price: i.price,
        inGe500: i.inGe500,
      })),
    },
    { headers: { "Cache-Control": "public, max-age=60, s-maxage=300" } }
  );
}
