import Link from "next/link";
import { Search } from "./Search";
import { fmtIndex, fmtPct, toneOf } from "@/lib/format";
import { getIndexHeader, getBreadth, getSectorBoard } from "@/lib/queries";

export function Wordmark() {
  return (
    <Link href="/" className="wordmark" aria-label="GE500 home">
      <span className="ge">GE</span>
      <span className="five">500</span>
    </Link>
  );
}

export function Masthead() {
  return (
    <header className="masthead">
      <div className="shell masthead-inner">
        <Wordmark />
        <nav className="nav">
          <Link href="/markets">Markets</Link>
          <Link href="/indices/ge500">GE500</Link>
          <Link href="/indices/ge500-equal">Equal Weight</Link>
          <Link href="/macro/bond">Bond</Link>
          <Link href="/news">Report</Link>
          <Link href="/methodology">Methodology</Link>
        </nav>
        <Search />
      </div>
    </header>
  );
}

/** The tape: a compact strip of headline numbers on every page. */
export async function Tape() {
  const [ge, ew, breadth, sectors] = await Promise.all([
    getIndexHeader("GE500"),
    getIndexHeader("GE500EW"),
    getBreadth("MARKET", 3),
    getSectorBoard(),
  ]);
  if (!ge) return null;
  const latestBreadth = breadth.at(-1);
  const best = sectors[0];
  const worst = sectors.at(-1);

  const item = (k: string, v: string, tone?: string) => (
    <div className="tape-item" key={k}>
      <span className="k">{k}</span>
      <span className={`v ${tone ?? ""}`}>{v}</span>
    </div>
  );

  return (
    <div className="tape">
      <div className="shell tape-inner">
        {item("GE500", `${fmtIndex(ge.value)}  ${fmtPct(ge.ret1d)}`, toneOf(ge.ret1d))}
        {ew && item("GE500 EW", fmtPct(ew.ret1d), toneOf(ew.ret1d))}
        {latestBreadth?.pctUp != null &&
          item(
            "ADVANCING",
            `${(latestBreadth.pctUp * 100).toFixed(0)}%`,
            latestBreadth.pctUp > 0.5 ? "up" : "down"
          )}
        {best && item(`BEST ${best.name.toUpperCase()}`, fmtPct(best.ret1d), toneOf(best.ret1d))}
        {worst &&
          item(`WORST ${worst.name.toUpperCase()}`, fmtPct(worst.ret1d), toneOf(worst.ret1d))}
        {item("AS OF", ge.date, "dim")}
      </div>
    </div>
  );
}

export function Footer() {
  return (
    <footer className="footer">
      <div className="shell">
        <div className="footer-grid">
          <div>
            <h4>Indices</h4>
            <ul>
              <li><Link href="/indices/ge500">GE500</Link></li>
              <li><Link href="/indices/ge500-equal">GE500 Equal Weight</Link></li>
              <li><Link href="/markets">Market screens</Link></li>
              <li><Link href="/macro/bond">Bond &amp; purchasing power</Link></li>
            </ul>
          </div>
          <div>
            <h4>Reference</h4>
            <ul>
              <li><Link href="/methodology">Methodology</Link></li>
              <li><Link href="/methodology#provenance">Data provenance</Link></li>
              <li><Link href="/methodology#limitations">Known limitations</Link></li>
              <li><Link href="/about">About &amp; disclaimer</Link></li>
            </ul>
          </div>
          <div>
            <h4>Data</h4>
            <ul>
              <li>
                <a href="https://oldschool.runescape.wiki/w/RuneScape:Real-time_Prices"
                   rel="noopener noreferrer" target="_blank">
                  OSRS Wiki real-time prices
                </a>
              </li>
              <li>
                <a href="https://api.weirdgloop.org/" rel="noopener noreferrer" target="_blank">
                  Weirdgloop exchange history
                </a>
              </li>
              <li><Link href="/news">Daily market report</Link></li>
            </ul>
          </div>
        </div>
        <p className="disclaimer">
          GE500 is an unofficial fan project. It is not affiliated with, endorsed by, or
          connected to Jagex Ltd. Old School RuneScape and RuneScape are trademarks of
          Jagex Ltd. Prices are derived from public community data sources and are
          provided for information and entertainment only — nothing here is advice of any
          kind. No RuneScape account credentials are required, requested or collected.
        </p>
      </div>
    </footer>
  );
}
