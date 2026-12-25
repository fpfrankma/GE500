import type { Metadata } from "next";
import Link from "next/link";
import { Panel } from "@/components/Panels";
import { Beacon } from "@/components/Beacon";

export const revalidate = 3600;

export const metadata: Metadata = {
  title: "About GE500",
  description:
    "GE500 is an unofficial fan project tracking the Old School RuneScape Grand Exchange. Not affiliated with Jagex. Data sources, credits, limitations and privacy.",
  alternates: { canonical: "/about" },
};

export default function AboutPage() {
  return (
    <>
      <Beacon route="/about" />
      <div className="section">
        <div className="crumb">Reference</div>
        <h1 className="page-title">About</h1>
        <p className="lede" style={{ maxWidth: "80ch" }}>
          GE500 treats the Old School RuneScape Grand Exchange as what it is — a large,
          liquid market with real price formation — and applies ordinary market-data
          methods to it.
        </p>
      </div>

      <div className="section grid grid-2">
        <Panel title="Unofficial fan project">
          <div className="small dim">
            <p style={{ marginTop: 0 }}>
              GE500 is an independent, unofficial fan project. It is{" "}
              <strong className="dim">
                not affiliated with, endorsed by, sponsored by, or connected to Jagex Ltd
              </strong>{" "}
              in any way.
            </p>
            <p>
              Old School RuneScape and RuneScape are trademarks of Jagex Ltd. Those names
              are used here only to identify the game this site reports on, which is
              nominative use — no claim of ownership or affiliation is made or implied.
              No Jagex artwork, fonts, logos or other assets are used anywhere on this
              site; the visual design is original.
            </p>
            <p>
              If you are looking for the official game, go to{" "}
              <a
                href="https://oldschool.runescape.com"
                rel="noopener noreferrer nofollow"
                target="_blank"
              >
                oldschool.runescape.com
              </a>
              .
            </p>
          </div>
        </Panel>

        <Panel title="Privacy and account safety">
          <div className="small dim">
            <p style={{ marginTop: 0 }}>
              <strong className="dim">
                No RuneScape credentials are required, requested or collected.
              </strong>{" "}
              There is no login on this site. Nobody from GE500 will ever ask you for your
              account name, password, bank PIN, or authenticator code. If any site or
              person claiming to be GE500 asks for those, it is not us.
            </p>
            <p>
              There are no user accounts, no watchlists, and no personal data stored. The
              site keeps aggregate traffic counts only — page views by route — with no
              cookies, no cross-site tracking, no advertising identifiers, and no
              fingerprinting.
            </p>
          </div>
        </Panel>
      </div>

      <div className="section grid grid-2">
        <Panel title="Data sources and credits">
          <div className="small dim">
            <p style={{ marginTop: 0 }}>
              This project exists because two community efforts publish market data
              openly. Both deserve the credit for the underlying numbers.
            </p>
            <ul style={{ paddingLeft: 18 }}>
              <li>
                <a
                  href="https://oldschool.runescape.wiki/w/RuneScape:Real-time_Prices"
                  rel="noopener noreferrer"
                  target="_blank"
                >
                  OSRS Wiki real-time prices
                </a>{" "}
                — instant-buy and instant-sell trade averages and volumes: from RuneLite
                clients until 30 September 2026, from Jagex across all game clients since.
                This is the live feed behind every observed value.
              </li>
              <li>
                <a
                  href="https://api.weirdgloop.org/"
                  rel="noopener noreferrer"
                  target="_blank"
                >
                  Weirdgloop exchange history
                </a>{" "}
                — the wiki&rsquo;s own database of official in-game guide prices going
                back to 2015, used for reconstructed history.
              </li>
            </ul>
            <p>
              GE500 accesses both through their public APIs with a descriptive user agent
              and contact address, caches aggressively, and paces requests. Nothing here
              scrapes a website, automates a game client, or touches anyone&rsquo;s
              account.
            </p>
          </div>
        </Panel>

        <Panel title="What this is for">
          <div className="small dim">
            <p style={{ marginTop: 0 }}>
              Information and entertainment. Nothing on this site is advice of any kind,
              financial or otherwise, and none of it concerns real money.
            </p>
            <p>
              Prices are historical and delayed. Indices are provisional and the
              methodology is a draft that may change; when it does, the change is dated
              and all series are rebuilt. Read the{" "}
              <Link href="/methodology#limitations">known limitations</Link> before
              drawing conclusions — particularly the survivorship caveat on any history
              before September 2026.
            </p>
            <p>
              Real-world trading of in-game items or currency breaks the game&rsquo;s
              rules. This site describes an in-game market and does not facilitate,
              encourage or take a view on anything outside it.
            </p>
          </div>
        </Panel>
      </div>

      <div className="section">
        <Panel title="Colophon">
          <p className="small dim" style={{ marginTop: 0 }}>
            Market data is collected hourly by a Python service and stored in PostgreSQL.
            Index levels are computed in one place in that service, and this website reads
            them. It works out only simple figures from them, such as the change over 30
            days, a rebased comparison or the realized volatility. Charts are rendered on the server as plain SVG — there
            is no charting library and almost no client-side JavaScript, which is why
            pages load as fast as they do.
          </p>
        </Panel>
      </div>
    </>
  );
}
