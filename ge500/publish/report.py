"""Deterministic daily market report.

No language model is involved. Sentence selection is rule-based and every
figure is read from the published tables, so the prose cannot contain a number
that is not in the data. `facts_json` stores exactly the values the sentences
were built from, which makes any published sentence checkable after the fact.
"""

from __future__ import annotations

import json
import logging
from datetime import date as Date

import psycopg

from ge500.jobs import HEAL_WINDOW_DAYS

log = logging.getLogger(__name__)

GENERATOR = "deterministic-v1"

# Every item with the figures of day %(d)s, and whether it was in the GE500 basket of that day. The table
# item_daily_snapshot only has the newest day, so just the names and sectors come from it.
_DAY = """WITH report_day AS (
    SELECT s.item_id, s.name, s.slug, s.sector, d.traded_value::float8 AS traded_value,
           CASE WHEN d.return_1d < 'Infinity' THEN d.return_1d END AS ret_1d,
           s.item_id IN (SELECT c.item_id FROM index_constituents c JOIN indices i USING (index_id)
                         WHERE i.code = 'GE500' AND c.effective_date =
                               (SELECT max(c2.effective_date) FROM index_constituents c2
                                WHERE c2.index_id = i.index_id AND c2.effective_date <= %(d)s)) AS in_ge500
    FROM item_daily_snapshot s JOIN daily_price_stats d ON d.item_id = s.item_id AND d.date = %(d)s)
"""


def _pct(x: float | None, digits: int = 2) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:+.{digits}f}%"


LITTLE = 0.0015         # below this a day is called little changed
EVEN = 0.05             # advancers and decliners closer than this are no majority


def _direction(x: float | None) -> str:
    if x is None:
        return "was unchanged"
    if x > LITTLE:
        return "finished higher"
    if x < -LITTLE:
        return "finished lower"
    return "finished little changed"


def _gp(value: float | None) -> str:
    if value is None:
        return "n/a"
    for unit, div in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(value) >= div:
            return f"{value / div:,.1f}{unit}"
    return f"{value:,.0f}"


def gather_facts(conn: psycopg.Connection, report_date: Date | None = None) -> dict | None:
    with conn.cursor() as cur:
        cur.execute("""SELECT max(v.date) FROM index_values v
                       JOIN indices i USING (index_id) WHERE i.code = 'GE500'""")
        latest = cur.fetchone()[0]
        target = report_date or latest
        if target is None:
            return None

        def index_row(code):
            cur.execute(
                """SELECT v.value, v.ret_1d, v.provenance, v.constituents,
                          v.effective_n, v.top10_weight
                   FROM index_values v JOIN indices i USING (index_id)
                   WHERE i.code = %s AND v.date = %s""", (code, target))
            return cur.fetchone()

        ge = index_row("GE500")
        if ge is None:
            return None
        ew = index_row("GE500EW")

        cur.execute("""SELECT pct_up, pct_down, pct_above_ma30, n_comparable,
                              new_30d_highs, new_30d_lows, breadth_score
                       FROM breadth_daily WHERE scope='MARKET' AND date=%s""", (target,))
        breadth = cur.fetchone()

        cur.execute(
            """SELECT i.sector, i.name, v.ret_1d FROM index_values v
               JOIN indices i USING (index_id)
               WHERE i.kind='sector' AND v.date=%s AND v.ret_1d IS NOT NULL
               ORDER BY v.ret_1d DESC""", (target,))
        sectors = cur.fetchall()

        # The figures of that day. item_daily_snapshot only has the newest day; names and sectors come from it.
        cur.execute(
            _DAY + """SELECT c.item_id, s.name, s.slug, c.contribution, c.weight, r.ret_1d, s.sector
               FROM index_contributions c
               JOIN indices i USING (index_id)
               JOIN item_daily_snapshot s USING (item_id)
               LEFT JOIN report_day r USING (item_id)
               WHERE i.code='GE500' AND c.date=%(d)s
               ORDER BY c.contribution DESC, c.item_id""", {"d": target})
        contributions = cur.fetchall()

        cur.execute(
            _DAY + """SELECT name, slug, ret_1d, traded_value, sector FROM report_day
               WHERE in_ge500 AND ret_1d IS NOT NULL ORDER BY ret_1d DESC, item_id LIMIT 5""", {"d": target})
        gainers = cur.fetchall()
        cur.execute(
            _DAY + """SELECT name, slug, ret_1d, traded_value, sector FROM report_day
               WHERE in_ge500 AND ret_1d IS NOT NULL ORDER BY ret_1d ASC, item_id LIMIT 5""", {"d": target})
        losers = cur.fetchall()
        cur.execute(
            _DAY + """SELECT name, slug, traded_value, ret_1d, sector FROM report_day
               WHERE in_ge500 AND traded_value IS NOT NULL ORDER BY traded_value DESC, item_id LIMIT 5""", {"d": target})
        active = cur.fetchall()
        # Same-day value only: the series restarts after a source-panel change,
        # and an older value would describe a different population of trades.
        cur.execute("""SELECT value FROM macro_series
                       WHERE code='ACTIVITY_GP_7D' AND date <= %s AND date > %s - 2
                       ORDER BY date DESC LIMIT 1""", (target, target))
        activity = cur.fetchone()

    def sector_entry(row):
        return {"sector": row[0], "name": row[1], "ret_1d": row[2]}

    facts = {
        "date": str(target),
        "ge500": {"value": ge[0], "ret_1d": ge[1], "provenance": ge[2],
                  "constituents": ge[3], "effective_n": ge[4], "top10_weight": ge[5]},
        "ge500_equal": ({"value": ew[0], "ret_1d": ew[1]} if ew else None),
        "breadth": ({"pct_up": breadth[0], "pct_down": breadth[1],
                     "pct_above_ma30": breadth[2], "n_comparable": breadth[3],
                     "new_30d_highs": breadth[4], "new_30d_lows": breadth[5],
                     "breadth_score": breadth[6]} if breadth else None),
        "sectors": [sector_entry(r) for r in sectors],
        "top_contributors": [
            {"item_id": r[0], "name": r[1], "slug": r[2], "contribution": r[3],
             "weight": r[4], "ret_1d": r[5], "sector": r[6]} for r in contributions[:5]],
        "bottom_contributors": [
            {"item_id": r[0], "name": r[1], "slug": r[2], "contribution": r[3],
             "weight": r[4], "ret_1d": r[5], "sector": r[6]} for r in contributions[-5:][::-1]],
        "gainers": [{"name": r[0], "slug": r[1], "ret_1d": r[2],
                     "traded_value": r[3], "sector": r[4]} for r in gainers],
        "losers": [{"name": r[0], "slug": r[1], "ret_1d": r[2],
                    "traded_value": r[3], "sector": r[4]} for r in losers],
        "most_active": [{"name": r[0], "slug": r[1], "traded_value": r[2],
                         "ret_1d": r[3], "sector": r[4]} for r in active],
        "activity_gp_7d": activity[0] if activity else None,
    }
    return facts


def compose(facts: dict) -> tuple[str, str, list[str]]:
    """Return (headline, summary, paragraphs). Rule-based, no generation."""
    ge = facts["ge500"]
    ret = ge["ret_1d"]
    breadth = facts.get("breadth")
    sectors = facts.get("sectors") or []

    headline = f"GE500 {_direction(ret)} at {ge['value']:,.2f}" + (
        f" ({_pct(ret)})" if ret is not None else "")

    parts: list[str] = []
    first = f"GE500 {_direction(ret)} at {ge['value']:,.2f}"
    if ret is not None:
        first += f", {_pct(ret)} on the day"
    first += "."
    parts.append(first)

    # breadth agreement / disagreement is the editorial point of the whole site
    if breadth and breadth.get("pct_up") is not None and ret is not None:
        # Advancers against decliners: many items don't move at all, so "less than half rose" isn't "most fell"
        pct_up, pct_down = breadth["pct_up"], breadth.get("pct_down")
        clause = (f"{pct_up * 100:.0f}% of the {breadth['n_comparable']:,} comparable constituents advanced"
                  + (f" and {pct_down * 100:.0f}% declined" if pct_down is not None else ""))
        pct_down = 1 - pct_up if pct_down is None else pct_down
        lead = pct_up - pct_down
        if abs(ret) <= LITTLE or abs(lead) < EVEN:
            parts.append(f"Breadth: {clause}.")
        elif ret * lead > 0:
            parts.append(f"Breadth confirmed the move: {clause}.")
        else:
            parts.append(f"Breadth disagreed with the headline: {clause}, "
                         f"so the index move reflects where trading value is "
                         f"concentrated rather than the typical item.")

    ew = facts.get("ge500_equal")
    if ew and ew.get("ret_1d") is not None and ret is not None:
        gap = ew["ret_1d"] - ret
        if abs(gap) >= 0.002:
            leader = "outperformed" if gap > 0 else "underperformed"
            parts.append(f"GE500 Equal Weight {leader} the headline index, "
                         f"{_pct(ew['ret_1d'])} against {_pct(ret)}.")

    if sectors:
        best, worst = sectors[0], sectors[-1]
        parts.append(f"{best['name']} led sectors at {_pct(best['ret_1d'])}, "
                     f"while {worst['name']} lagged at {_pct(worst['ret_1d'])}.")

    top = facts.get("top_contributors") or []
    bottom = facts.get("bottom_contributors") or []
    if ret is not None and ret < 0 and bottom and bottom[0]["contribution"] is not None:
        c = bottom[0]
        parts.append(f"{c['name']} subtracted the most from the index "
                     f"({_pct(c['contribution'], 3)} of index return on a "
                     f"{c['weight'] * 100:.1f}% weight).")
    elif ret is not None and ret > 0 and top and top[0]["contribution"] is not None:
        c = top[0]
        parts.append(f"{c['name']} added the most to the index "
                     f"({_pct(c['contribution'], 3)} of index return on a "
                     f"{c['weight'] * 100:.1f}% weight).")

    if facts.get("activity_gp_7d"):
        parts.append(f"Trading activity averaged {_gp(facts['activity_gp_7d'])} gp per day "
                     f"over the past week.")

    summary = " ".join(parts[:3])
    return headline, summary, parts


def generate(conn: psycopg.Connection, report_date: Date | None = None) -> str | None:
    facts = gather_facts(conn, report_date)
    if facts is None:
        log.warning("no data available for a market report")
        return None
    headline, summary, paragraphs = compose(facts)
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO market_reports (date, headline, summary, body_json,
                                           facts_json, generator, generated_at)
               VALUES (%s,%s,%s,%s,%s,%s, now())
               ON CONFLICT (date) DO UPDATE SET
                   headline = EXCLUDED.headline, summary = EXCLUDED.summary,
                   body_json = EXCLUDED.body_json, facts_json = EXCLUDED.facts_json,
                   generator = EXCLUDED.generator, generated_at = now()""",
            (facts["date"], headline, summary, json.dumps({"paragraphs": paragraphs}),
             json.dumps(facts, default=str), GENERATOR))
    log.info("market report for %s: %s", facts["date"], headline)
    return headline


def outdated(conn: psycopg.Connection) -> list[Date]:
    """Days that need a report: without one, with another level than the index has now, or recent enough that late
    data can still have changed the rest. Only days the contributions reach back to, and none from before the
    first report there ever was."""
    with conn.cursor() as cur:
        cur.execute("""SELECT v.date FROM index_values v JOIN indices i USING (index_id)
                       LEFT JOIN market_reports r ON r.date = v.date
                       WHERE i.code = 'GE500'
                         AND v.date >= (SELECT min(c.date) FROM index_contributions c WHERE c.index_id = i.index_id)
                         AND v.date >= COALESCE((SELECT min(date) FROM market_reports), v.date)
                         AND (r.date IS NULL
                              OR v.date >= (SELECT max(date) FROM index_values w WHERE w.index_id = i.index_id) - %s
                              OR abs((r.facts_json->'ge500'->>'value')::float8 - v.value) > 0.005)
                       ORDER BY v.date""", (HEAL_WINDOW_DAYS,))
        return [r[0] for r in cur.fetchall()]


def generate_all(conn: psycopg.Connection) -> int:
    """The newest report, and every older one that is missing or no longer right."""
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM market_reports")
        first_ever = cur.fetchone()[0] == 0
    dates = outdated(conn)
    for day in dates[-1:] if first_ever else dates:
        generate(conn, day)
    return len(dates)
