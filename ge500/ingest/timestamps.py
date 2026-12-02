"""UTC interval arithmetic. Source interval timestamps != our ingestion timestamps."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

FIVE_MIN = timedelta(minutes=5)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)

# How long after an interval closes before we trust the source to have finalized it.
FIVE_MIN_FINALIZE_DELAY = timedelta(minutes=2)
HOUR_FINALIZE_DELAY = timedelta(minutes=5)
DAY_FINALIZE_DELAY = timedelta(minutes=20)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def from_unix(ts: int | float) -> datetime:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc)


def to_unix(dt: datetime) -> int:
    if dt.tzinfo is None:
        raise ValueError("naive datetime; all interval math is timezone-aware UTC")
    return int(dt.timestamp())


def floor_5m(dt: datetime) -> datetime:
    dt = dt.astimezone(timezone.utc).replace(second=0, microsecond=0)
    return dt.replace(minute=(dt.minute // 5) * 5)


def prev_completed_5m(now: datetime | None = None) -> datetime:
    """Start of the most recent 5-minute block that has closed and settled."""
    now = now or utc_now()
    candidate = floor_5m(now) - FIVE_MIN
    if now < candidate + FIVE_MIN + FIVE_MIN_FINALIZE_DELAY:
        candidate -= FIVE_MIN
    return candidate


def five_min_range(start: datetime, end: datetime) -> list[datetime]:
    out, cur = [], floor_5m(start)
    while cur <= end:
        out.append(cur)
        cur += FIVE_MIN
    return out


def floor_hour(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def floor_day(dt: datetime) -> datetime:
    return floor_hour(dt).replace(hour=0)


def prev_completed_hour(now: datetime | None = None) -> datetime:
    """Start of the most recent hour that has closed AND had time to finalize."""
    now = now or utc_now()
    candidate = floor_hour(now) - HOUR
    if now < candidate + HOUR + HOUR_FINALIZE_DELAY:
        candidate -= HOUR
    return candidate


def prev_completed_day(now: datetime | None = None) -> datetime:
    """UTC midnight opening the most recent finalized 24h window."""
    now = now or utc_now()
    candidate = floor_day(now) - DAY
    if now < candidate + DAY + DAY_FINALIZE_DELAY:
        candidate -= DAY
    return candidate


def hour_range(start: datetime, end: datetime) -> list[datetime]:
    """Hour starts in [start, end], inclusive, ascending."""
    out = []
    cur = floor_hour(start)
    while cur <= end:
        out.append(cur)
        cur += HOUR
    return out


def day_range(start: datetime, end: datetime) -> list[datetime]:
    out = []
    cur = floor_day(start)
    while cur <= end:
        out.append(cur)
        cur += DAY
    return out
