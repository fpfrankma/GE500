"""Structural exclusions from index membership.

These are NOT liquidity screens. They remove items that would make the index
measure the wrong thing regardless of how liquid they are, and each carries a
stated reason so the decision is auditable.

bundle_double_count
    Armour/robe "sets" are placeholder items that trade on the GE alongside
    their own components (e.g. "Torva armour set" alongside Torva full helm,
    platebody and platelegs). Including both counts the same underlying goods
    twice and inflates whichever sector the set belongs to. Measured on the
    live data, set items carry ~6% of top-750 traded value. Components are
    kept (they are the primary market); the bundle wrapper is dropped.

monetary_instrument
    Old school bond is redeemable for membership and is effectively the
    gp/real-currency exchange rate. An index of goods prices must not contain
    the currency instrument used to price those goods — the same reason an
    equity index excludes the exchange rate of its own denomination. The bond
    is tracked separately as a macro series.

noted_duplicate
    A handful of items exist as separately-listed "note" forms of a good that
    is already in the universe; including both double-counts the good.
"""

from __future__ import annotations

import re

import psycopg

# Matched against EXAMINE text: the game itself declares bundle items with the
# phrase "A set containing ...", which is stronger evidence than any name rule.
EXAMINE_EXCLUSION_PATTERNS: list[tuple[str, str, str]] = [
    (r"^A set containing", "bundle_double_count",
     "Examine text declares the item to be a set of separately traded parts"),
]

EXCLUSION_PATTERNS: list[tuple[str, str, str]] = [
    (r"(armour|armor|robes?|weapon) set$|^.+ set \(.+\)$",
     "bundle_double_count",
     "Set placeholder item trading alongside its own components"),
    (r"^Old school bond$",
     "monetary_instrument",
     "Currency instrument (membership/gp exchange rate), not a good"),
    (r" note$",
     "noted_duplicate",
     "Noted form of a good already present in the universe"),
]

COMPILED = [(re.compile(p, re.IGNORECASE), code, reason)
            for p, code, reason in EXCLUSION_PATTERNS]
COMPILED_EXAMINE = [(re.compile(p, re.IGNORECASE), code, reason)
                    for p, code, reason in EXAMINE_EXCLUSION_PATTERNS]


def exclusion_for(name: str, examine: str | None = None) -> tuple[str, str] | None:
    for pattern, code, reason in COMPILED:
        if pattern.search(name):
            return code, reason
    for pattern, code, reason in COMPILED_EXAMINE:
        if pattern.search(examine or ""):
            return code, reason
    return None


def apply_exclusions(conn: psycopg.Connection) -> int:
    """Recompute index_exclusions from current item names. Idempotent."""
    with conn.cursor() as cur:
        cur.execute("SELECT item_id, name, examine FROM items")
        rows = [(item_id, *exc)
                for item_id, name, examine in cur.fetchall()
                if (exc := exclusion_for(name or "", examine))]
        cur.execute("TRUNCATE index_exclusions")
        cur.executemany(
            """INSERT INTO index_exclusions (item_id, reason_code, reason)
               VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
            rows,
        )
    return len(rows)


def excluded_ids(conn: psycopg.Connection) -> set[int]:
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT item_id FROM index_exclusions")
        return {r[0] for r in cur.fetchall()}
