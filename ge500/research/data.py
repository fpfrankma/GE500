"""Load the published read models into frames the finders share.

Everything here reads tables the publisher wrote from the locked methodology.
No index mathematics is repeated; the research layer measures already-published
series.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
import psycopg

log = logging.getLogger(__name__)

EQUIPMENT_SECTORS = [
    "Melee Equipment", "Ranged Equipment", "Magic Equipment", "Equipment Accessories",
]
SUPPLY_SECTORS = [
    "Herblore Supplies", "Food & Potions", "Skilling Supplies",
    "Runes, Ammunition & Charges", "Raw Materials",
]


@dataclass
class ResearchData:
    values: pd.DataFrame          # date x index name -> level
    provenance: pd.DataFrame      # date x index name -> tier
    meta: pd.DataFrame            # index metadata (code, name, kind, sector)
    breadth: pd.DataFrame         # date x metric, MARKET scope
    sector_breadth: pd.DataFrame
    contributions: pd.DataFrame   # index_code, date, item, weight, contribution
    items: pd.DataFrame           # item_daily_snapshot
    bond: pd.Series               # gp price of Old School Bond
    activity: pd.Series           # 7d mean traded value
    wg: pd.DataFrame              # long-run item prices (weirdgloop), for item studies

    # The research window is defined by the HEADLINE index, never by the earliest
    # series in the table. The 2015-2018 equal-weight backcast is published as a
    # separate index; letting it set the window would silently drag every
    # long-run comparison into an era where the methodology does not apply.
    HEADLINE = "GE500"

    @property
    def start(self) -> pd.Timestamp:
        if self.HEADLINE in self.values.columns:
            return self.values[self.HEADLINE].dropna().index.min()
        return self.values.index.min()

    @property
    def end(self) -> pd.Timestamp:
        if self.HEADLINE in self.values.columns:
            return self.values[self.HEADLINE].dropna().index.max()
        return self.values.index.max()

    def gear(self) -> pd.Series:
        """Unweighted mean of the equipment sector indices, each from 1.0 at the first shared date."""
        cols = [c for c in EQUIPMENT_SECTORS if c in self.values.columns]
        frame = self.values[cols].dropna()
        return (frame / frame.iloc[0]).mean(axis=1).rename("Equipment") if len(frame) else pd.Series(dtype=float)

    def series(self, name: str) -> pd.Series:
        return self.values[name].dropna()

    def sector_names(self) -> list[str]:
        return sorted(self.meta[self.meta["kind"] == "sector"]["name"].tolist())

    def tier_for(self, name: str, start: pd.Timestamp, end: pd.Timestamp) -> str:
        """Worst (least authoritative) provenance covering a window: a window
        that touches reconstructed data must never be labelled observed."""
        if name not in self.provenance.columns:
            return "RECONSTRUCTED"
        window = self.provenance[name].loc[start:end].dropna()
        if window.empty:
            return "RECONSTRUCTED"
        tiers = set(window)
        for tier in ("BACKCAST", "RECONSTRUCTED", "OBSERVED"):
            if tier in tiers:
                return tier
        return "RECONSTRUCTED"


def load(conn: psycopg.Connection) -> ResearchData:
    meta = pd.read_sql("SELECT index_id, code, name, kind, sector FROM indices", conn)

    iv = pd.read_sql(
        """SELECT i.name, v.date, v.value, v.provenance
           FROM index_values v JOIN indices i USING (index_id) ORDER BY v.date""", conn)
    iv["date"] = pd.to_datetime(iv["date"])
    values = iv.pivot_table(index="date", columns="name", values="value")
    provenance = iv.pivot_table(index="date", columns="name", values="provenance",
                                aggfunc="first")

    br = pd.read_sql(
        """SELECT date, pct_up, pct_down, pct_above_ma30, n_comparable,
                  new_30d_highs, new_30d_lows, breadth_score
           FROM breadth_daily WHERE scope = 'MARKET' ORDER BY date""", conn)
    br["date"] = pd.to_datetime(br["date"])
    breadth = br.set_index("date")

    sb = pd.read_sql(
        """SELECT scope AS sector, date, pct_up, pct_above_ma30, n_comparable
           FROM breadth_daily WHERE scope <> 'MARKET' ORDER BY date""", conn)
    sb["date"] = pd.to_datetime(sb["date"])

    contrib = pd.read_sql(
        """SELECT i.code AS index_code, c.date, c.item_id, c.weight, c.contribution,
                  s.name, s.sector
           FROM index_contributions c JOIN indices i USING (index_id)
           LEFT JOIN item_daily_snapshot s USING (item_id)""", conn)
    contrib["date"] = pd.to_datetime(contrib["date"])

    items = pd.read_sql("SELECT * FROM item_daily_snapshot", conn)

    macro = pd.read_sql(
        "SELECT code, date, value FROM macro_series ORDER BY date", conn)
    macro["date"] = pd.to_datetime(macro["date"])
    bond = macro[macro["code"] == "BOND_GP"].set_index("date")["value"]
    activity = macro[macro["code"] == "ACTIVITY_GP_7D"].set_index("date")["value"]

    wg = pd.read_sql(
        """SELECT w.item_id, w.date, w.price, it.name,
                  c.sector
           FROM daily_prices_weirdgloop w
           JOIN items it USING (item_id)
           LEFT JOIN item_classifications c
             ON c.item_id = w.item_id AND c.taxonomy_version = 'v1'
           WHERE w.date >= (SELECT min(date) FROM index_values)""", conn)
    wg["date"] = pd.to_datetime(wg["date"])

    log.info("research data: %d indices, %s..%s, %d breadth days",
             values.shape[1], values.index.min().date(), values.index.max().date(),
             len(breadth))
    return ResearchData(values=values, provenance=provenance, meta=meta,
                        breadth=breadth, sector_breadth=sb, contributions=contrib,
                        items=items, bond=bond, activity=activity, wg=wg)
