"""Game-update calendar: what shipped near a market move.

The calendar is a CSV the operator supplies (it is not part of the repository;
see data/README.md for the format and how to build it from the OSRS Wiki's
yearly update pages). Its path is GE500_UPDATES_CSV, default
data/osrs_updates.csv. Each row records the date's precision, whether it was
checked against a primary source (`verified`) and where it came from
(`source_note`).

Update dates are context, never evidence of causation: the research engine
lists every update near a move, including the ones that complicate a story,
and only an event study (event_study.py) may measure a reaction around one.
The engine works with no calendar at all; event context is then empty.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pandas as pd

from ge500.config import PROJECT_ROOT

log = logging.getLogger(__name__)

DEFAULT_CALENDAR_PATH = PROJECT_ROOT / "data" / "osrs_updates.csv"


def calendar_path() -> Path:
    """GE500_UPDATES_CSV if set, else data/osrs_updates.csv in the project."""
    return Path(os.environ.get("GE500_UPDATES_CSV") or DEFAULT_CALENDAR_PATH).expanduser()


DISCLAIMER = (
    "UPDATE DATES ARE CONTEXT, NOT EVIDENCE — they come from the operator's update "
    "calendar, and rows marked verified=false (or month precision) have not been "
    "checked against a primary source. Verify every date before publishing, and do "
    "not present any update as the cause of a market move."
)


def load_calendar(path: Path | None = None, verified_only: bool = False) -> pd.DataFrame:
    """The update calendar, sorted by date. `verified_only` keeps just the rows
    checked against a primary source: anything that calls a date "verified" in
    its output must load the calendar this way."""
    path = calendar_path() if path is None else Path(path)
    if not path.exists():
        log.warning("no update calendar at %s; event context will be empty", path)
        return pd.DataFrame(columns=["date", "precision", "title", "category",
                                     "verified", "source_note"])
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    df["verified"] = df["verified"].astype(str).str.lower().eq("true")
    if verified_only:
        df = df[df["verified"]]
    return df.sort_values("date").reset_index(drop=True)


def updates_near(dates: list[pd.Timestamp], window_days: int = 45,
                 calendar: pd.DataFrame | None = None) -> pd.DataFrame:
    """Candidate updates within `window_days` of any supplied date.

    Returns a table with the signed day offset so a reader can see whether the
    update preceded or followed the market move. No causal language is attached.
    """
    cal = load_calendar() if calendar is None else calendar
    if cal.empty or not dates:
        return pd.DataFrame()
    rows = []
    for target in dates:
        target = pd.Timestamp(target)
        near = cal[(cal["date"] - target).abs() <= pd.Timedelta(days=window_days)]
        for r in near.itertuples():
            rows.append({
                "market_date": target.date(),
                "update_date": r.date.date(),
                "days_after_market_date": (r.date - target).days,
                "title": r.title,
                "category": r.category,
                "date_precision": r.precision,
                "verified": r.verified,
            })
    return pd.DataFrame(rows).sort_values(["market_date", "update_date"]) if rows else pd.DataFrame()
