/**
 * Traffic beacon. A 1x1 image request rendered server-side into the page: no
 * client JavaScript, no cookie, no identifier. See /api/hit for what is stored.
 */
export function Beacon({ route }: { route: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={`/api/hit?r=${encodeURIComponent(route)}`}
      alt=""
      width={1}
      height={1}
      aria-hidden="true"
      style={{ position: "absolute", width: 1, height: 1, opacity: 0 }}
    />
  );
}
