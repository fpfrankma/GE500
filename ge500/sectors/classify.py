"""Classification pipeline: rules -> reviewed overrides -> database.

Reproducible: running it again from the same code and item table produces
byte-identical labels. Overrides always win over rules and are recorded with
method='override', review_status='reviewed'.
"""

from __future__ import annotations

import logging

import pandas as pd
import psycopg

from ge500.sectors.overrides import OVERRIDES
from ge500.sectors.rules import classify_name
from ge500.sectors.taxonomy import SECTORS, TAXONOMY_VERSION

log = logging.getLogger(__name__)


def classify_all(items: pd.DataFrame) -> pd.DataFrame:
    """items: DataFrame with item_id, name. Returns classification rows."""
    out = []
    for item_id, name in zip(items["item_id"], items["name"]):
        override = OVERRIDES.get(int(item_id))
        if override is not None:
            sector, sub, note, status = override
            out.append((int(item_id), sector, sub, "override", 1.0, status, note))
            continue
        sector, sub, method, conf = classify_name(name or "")
        out.append((int(item_id), sector, sub, method, conf, "unreviewed", None))
    frame = pd.DataFrame(out, columns=[
        "item_id", "sector", "subindustry", "classification_method",
        "classification_confidence", "review_status", "review_note"])
    unknown = set(frame["sector"]) - set(SECTORS)
    if unknown:
        raise ValueError(f"classifier produced sectors outside the taxonomy: {unknown}")
    return frame


def store(conn: psycopg.Connection, frame: pd.DataFrame,
          version: str = TAXONOMY_VERSION) -> int:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM item_classifications WHERE taxonomy_version = %s", (version,))
        cur.executemany(
            """INSERT INTO item_classifications
               (item_id, taxonomy_version, sector, subindustry,
                classification_method, classification_confidence,
                review_status, review_note)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            [(r.item_id, version, r.sector, r.subindustry, r.classification_method,
              r.classification_confidence, r.review_status, r.review_note)
             for r in frame.itertuples()],
        )
    return len(frame)


def load_sectors(conn: psycopg.Connection,
                 version: str = TAXONOMY_VERSION) -> pd.DataFrame:
    return pd.read_sql(
        """SELECT c.item_id, c.sector, c.subindustry, c.classification_method,
                  c.classification_confidence, c.review_status, i.name
           FROM item_classifications c JOIN items i USING (item_id)
           WHERE c.taxonomy_version = %(v)s""",
        conn, params={"v": version})
