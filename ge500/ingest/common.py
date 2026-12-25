"""Shared ingest helpers: tolerant field parsing and stub-item creation."""

from __future__ import annotations

import logging
import math
from decimal import Decimal

import psycopg

log = logging.getLogger(__name__)

MAX_ITEM_ID = 2**31 - 1     # integer column
MAX_VOLUME = 2**63 - 1      # bigint column


class RowParseError(ValueError):
    pass


def opt_number(obj: dict, key: str):
    """Return a numeric field or None. Anything non-numeric and non-null is an error."""
    val = obj.get(key)
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float, Decimal)):
        raise RowParseError(f"field {key!r} is not numeric: {val!r}")
    if not isinstance(val, int) and not math.isfinite(val):
        raise RowParseError(f"field {key!r} is not a finite number: {val!r}")
    return val


def price(obj: dict, key: str):
    """A price is a positive number, or None when nothing traded on that side."""
    val = opt_number(obj, key)
    if val is not None and val <= 0:
        raise RowParseError(f"field {key!r} is not a price: {val!r}")
    return val


def volume(obj: dict, key: str) -> int:
    """Volumes default to 0 when absent/null; negative volumes are malformed."""
    val = opt_number(obj, key)
    if val is None:
        return 0
    val = int(val)
    if val < 0:
        raise RowParseError(f"field {key!r} is negative: {val}")
    if val > MAX_VOLUME:
        raise RowParseError(f"field {key!r} is too large: {val}")
    return val


def parse_item_id(key: str | int) -> int:
    try:
        item_id = int(key)
    except (TypeError, ValueError):
        raise RowParseError(f"item id is not an integer: {key!r}") from None
    if not 0 < item_id <= MAX_ITEM_ID:
        raise RowParseError(f"item id out of range: {item_id}")
    return item_id


def ensure_items_exist(conn: psycopg.Connection, item_ids: set[int]) -> int:
    """Create stub rows for item ids the mapping hasn't delivered yet (e.g. a
    freshly released item). Never drop price data because metadata is late.
    Returns the number of stubs created."""
    if not item_ids:
        return 0
    with conn.cursor() as cur:
        cur.execute("SELECT item_id FROM items WHERE item_id = ANY(%s)", (list(item_ids),))
        known = {row[0] for row in cur.fetchall()}
        missing = sorted(item_ids - known)
        if not missing:
            return 0
        cur.executemany(
            """INSERT INTO items (item_id, name, is_stub)
               VALUES (%s, %s, true) ON CONFLICT (item_id) DO NOTHING""",
            [(i, f"<unknown item {i} - awaiting mapping>") for i in missing],
        )
    log.warning("created %d stub item(s) for ids not yet in mapping: %s",
                len(missing), missing[:20])
    return len(missing)
