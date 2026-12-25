"""DataFrame access layer for analytics. Read-only against source tables;
writes only to derived tables (daily_price_stats)."""

from __future__ import annotations

import logging
from datetime import date

import pandas as pd
import psycopg

log = logging.getLogger(__name__)


def load_daily_observations(conn: psycopg.Connection) -> pd.DataFrame:
    """Source daily observations (observed + source_historical), one row per
    (item_id, date). provenance='derived'/'backcast' rows can never appear here
    (the observation tables forbid nothing, so filter defensively anyway)."""
    df = pd.read_sql(
        """SELECT item_id, interval_start::date AS date, avg_high_price, avg_low_price,
                  high_price_volume, low_price_volume, provenance
           FROM price_observations_daily
           WHERE provenance IN ('observed', 'source_historical')
           ORDER BY item_id, date""",
        conn,
    )
    for col in ("avg_high_price", "avg_low_price"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def load_stats(conn: psycopg.Connection, columns: list[str] | None = None) -> pd.DataFrame:
    cols = ", ".join(["item_id", "date"] + (columns or [
        "representative_price", "traded_value", "total_volume", "return_1d",
        "return_7d", "return_30d",
        "volatility_30d", "moving_average_7d", "moving_average_30d",
        "high_30d", "low_30d", "observation_count", "source_quality",
    ]))
    df = pd.read_sql(f"SELECT {cols} FROM daily_price_stats ORDER BY item_id, date", conn)
    for col in df.columns:
        if col not in ("item_id", "date", "source_quality", "observation_count"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def load_items(conn: psycopg.Connection) -> pd.DataFrame:
    return pd.read_sql(
        """SELECT item_id, name, members, buy_limit, ge_value, high_alch, is_stub,
                  removed_from_mapping_at IS NOT NULL AS removed
           FROM items""",
        conn,
    )


def wide(stats: pd.DataFrame, value: str) -> pd.DataFrame:
    """Pivot stats to a date x item_id matrix on a full calendar index."""
    mat = stats.pivot(index="date", columns="item_id", values=value)
    mat.index = pd.to_datetime(mat.index)
    full = pd.date_range(mat.index.min(), mat.index.max(), freq="D")
    return mat.reindex(full)


def write_stats(conn: psycopg.Connection, stats: pd.DataFrame,
                start: date, end: date) -> int:
    """Replace derived rows in [start, end] deterministically via COPY."""
    cols = [
        "item_id", "date", "representative_price", "avg_high", "avg_low",
        "volume_high", "volume_low", "total_volume", "traded_value",
        "return_1d", "return_7d", "return_30d", "volatility_7d", "volatility_30d",
        "moving_average_7d", "moving_average_30d", "high_30d", "low_30d",
        "observation_count", "source_quality", "source_provenance",
    ]
    frame = stats[cols].copy()
    with conn.cursor() as cur:
        cur.execute("DELETE FROM daily_price_stats WHERE date BETWEEN %s AND %s", (start, end))
        with cur.copy(
            f"COPY daily_price_stats ({', '.join(cols)}) FROM STDIN"
        ) as copy:
            for row in frame.itertuples(index=False, name=None):
                copy.write_row(tuple(None if pd.isna(v) else v for v in row))
    return len(frame)
