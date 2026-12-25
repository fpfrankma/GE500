import { query } from "@/lib/db";

/**
 * Traffic counter. Called by a 1x1 beacon image embedded server-side, so it
 * needs no client JavaScript and sets no cookie.
 *
 * Privacy: the ONLY thing recorded is (date, normalised route, +1). No IP
 * address, user agent, referrer, session or identifier is read or stored, only
 * whether the browser says the request comes from this site's own page, so
 * visitors cannot be distinguished from one another or followed between pages.
 */
export const dynamic = "force-dynamic";

const ALLOWED = new Set([
  "/",
  "/markets",
  "/indices/ge500",
  "/indices/ge500-equal",
  "/macro/bond",
  "/methodology",
  "/about",
  "/news",
  "/news/[date]",
  "/item/[id]",
  "/sector/[slug]",
  "/search",
]);

const PIXEL = Buffer.from(
  "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7",
  "base64"
);

export async function GET(request: Request) {
  const route = new URL(request.url).searchParams.get("r") ?? "";
  // Only a page of this site embeds the image; a browser says so by itself.
  const own = request.headers.get("sec-fetch-site") === "same-origin";
  if (own && ALLOWED.has(route)) {
    try {
      await query(
        `INSERT INTO page_views (date, route, views)
         VALUES (current_date, $1, 1)
         ON CONFLICT (date, route) DO UPDATE SET views = page_views.views + 1`,
        [route]
      );
    } catch {
      // A counter must never break a page render.
    }
  }
  return new Response(PIXEL, {
    headers: {
      "Content-Type": "image/gif",
      "Cache-Control": "no-store, max-age=0",
    },
  });
}
