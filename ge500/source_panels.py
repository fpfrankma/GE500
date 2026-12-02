"""Source panels: WHICH population of trades a wiki price row measures.

The wiki real-time API is one URL, but it has measured two different things:

  runelite   .. 2026-09-30 10:05Z   trades reported by RuneLite clients only (a sample)
  jagex      2026-09-30 12:25Z ..   trades supplied by Jagex, all game clients (the census)

The wiki's API page (RS:REALTIME) states that data before 30 September 2026 came
from RuneLite only and that all new data comes from Jagex, covering every game
client. Between the two the source served essentially nothing (5m
intervals 10:05-12:20Z are empty or a handful of trades; the hourly 11:00Z
interval is permanently empty) -- the weekly game update. Averages carry
decimals from 07:00Z that morning while volume stays at the RuneLite level, so
the boundary is placed by volume, which is what actually changes meaning.

What the switch did to the data (measured 2026-10-18, see
docs/SOURCE_SWITCH_2026-09-30.md):

  * PRICES ARE CONTINUOUS. The cross-sectional median 2-day return of ~1,500
    liquid items across the switch is ~0, inside its normal range.
  * VOLUMES ARE NOT. The median item's unit volume rose ~1.4x, unevenly: bot-
    farmed goods (runes, feathers, logs, crafted jewellery) ~3x, a few items
    fell. RuneLite's share of trading differs by item, so the change is not a
    rescaling and cannot be undone with one factor.

Hence the rule every consumer follows:

  * price-derived quantities (returns, index levels, volatility) may span panels;
  * volume-derived quantities (traded value, median volume or traded value,
    liquidity tiers, volume ratios, activity totals, flip fill capacity) are
    never computed from a window that mixes panels. Transition intervals are
    used by neither.

Observation rows are not relabelled: the panel is a fact about the source,
derived from interval_start, so it lives here (and is published to the
`source_panels` read model for the web layer).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

UTC = timezone.utc

RUNELITE = "runelite"
JAGEX = "jagex"
TRANSITION = "transition"


@dataclass(frozen=True)
class Panel:
    code: str
    label: str
    starts_at: datetime | None   # first instant of the panel (UTC); None = open
    ends_at: datetime | None     # exclusive; None = still current
    description: str


PANELS: tuple[Panel, ...] = (
    Panel(
        RUNELITE, "RuneLite clients only", None,
        datetime(2026, 9, 30, 10, 5, tzinfo=UTC),
        "Trades reported by players running the RuneLite client: a large but "
        "partial sample whose coverage differs by item.",
    ),
    Panel(
        JAGEX, "Jagex, all game clients",
        datetime(2026, 9, 30, 12, 25, tzinfo=UTC), None,
        "Trades supplied by Jagex covering every game client.",
    ),
)

DAY = timedelta(days=1)


def _as_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError(f"naive datetime {ts!r}: source intervals are UTC instants")
    return ts.astimezone(UTC)


def panel_of_interval(start: datetime, length: timedelta) -> str:
    """The panel whose span contains the whole interval [start, start+length),
    else TRANSITION (the interval straddles a change or falls in the gap)."""
    start = _as_utc(start)
    end = start + length
    for p in PANELS:
        after_start = p.starts_at is None or start >= p.starts_at
        before_end = p.ends_at is None or end <= p.ends_at
        if after_start and before_end:
            return p.code
    return TRANSITION


def panel_of_day(day: date) -> str:
    """Panel of the UTC-midnight /24h window that opens on `day`."""
    return panel_of_interval(datetime(day.year, day.month, day.day, tzinfo=UTC), DAY)


def interval_panels(starts, length: timedelta | pd.Timedelta) -> np.ndarray:
    """Vectorised panel_of_interval for many interval starts of one length.
    Naive timestamps are taken as UTC (daily frames carry naive UTC dates)."""
    idx = pd.DatetimeIndex(starts)
    if idx.tz is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    length = pd.Timedelta(length)
    out = np.full(len(idx), TRANSITION, dtype=object)
    for p in PANELS:
        ok = np.ones(len(idx), dtype=bool)
        if p.starts_at is not None:
            ok &= np.asarray(idx >= pd.Timestamp(p.starts_at).tz_convert(None))
        if p.ends_at is not None:
            ok &= np.asarray(idx + length <= pd.Timestamp(p.ends_at).tz_convert(None))
        out[ok] = p.code
    return out


def day_panels(dates) -> np.ndarray:
    """Vectorised panel_of_day over daily dates (naive dates are UTC days)."""
    return interval_panels(dates, DAY)


def volume_window_mask(dates: pd.DatetimeIndex, min_days: int) -> np.ndarray:
    """Which days of a trailing window may feed a volume-derived statistic.

    Transition days never do. Of the panels present, the most recent one with at
    least `min_days` days in the window wins; if none has that many, the panel
    with the most days does (ties go to the more recent). The result never mixes
    panels, and uses only dates already in the window, so it adds no lookahead.
    """
    panels = day_panels(dates)
    order = [p.code for p in PANELS]
    counts = {code: int((panels == code).sum()) for code in order}
    present = [code for code in order if counts[code] > 0]
    if not present:
        return np.zeros(len(dates), dtype=bool)
    qualified = [code for code in present if counts[code] >= min_days]
    if qualified:
        chosen = qualified[-1]
    else:
        chosen = max(reversed(present), key=lambda code: counts[code])
    return panels == chosen


def segment_ids(dates: pd.DatetimeIndex) -> pd.Series:
    """Label consecutive runs of the same panel (for within-panel rolling stats);
    transition days get NaN so groupby drops them."""
    panels = pd.Series(day_panels(dates), index=dates)
    change = panels.ne(panels.shift()).cumsum()
    return change.where(panels != TRANSITION)


def panel_rolling_mean(daily: pd.Series, window: int, min_periods: int) -> pd.Series:
    """Trailing mean of a daily volume-derived series that restarts at every panel
    change and skips transition days (they get no value and feed none)."""
    segments = segment_ids(daily.index)
    out = daily.groupby(segments).transform(
        lambda x: x.rolling(window, min_periods=min_periods).mean())
    return out.where(segments.notna()).dropna()


def baseline_days(dates: pd.DatetimeIndex, latest: pd.Timestamp,
                  min_days: int) -> tuple[pd.DatetimeIndex, str | None, bool]:
    """Days of a trailing window usable as a volume baseline for judging `latest`.

    Returns (days, panel, comparable): the single-panel days chosen by
    volume_window_mask, that panel, and whether it is `latest`'s own panel - a
    ratio of `latest` to the baseline is only meaningful when it is.
    """
    dates = pd.DatetimeIndex(sorted(pd.DatetimeIndex(dates).unique()))
    keep = dates[volume_window_mask(dates, min_days)]
    if not len(keep):
        return keep, None, False
    panel = str(day_panels(keep[-1:])[0])
    return keep, panel, panel == str(day_panels([latest])[0])


def panel_rows() -> list[tuple]:
    """Rows for the `source_panels` read model (code, label, starts_at, ends_at,
    description), with the transition gap as its own row."""
    rows = [(p.code, p.label, p.starts_at, p.ends_at, p.description) for p in PANELS]
    for a, b in zip(PANELS, PANELS[1:]):
        if a.ends_at and b.starts_at and a.ends_at < b.starts_at:
            rows.append((TRANSITION, "Source changeover", a.ends_at, b.starts_at,
                         "The source served almost no data while it changed supplier; "
                         "intervals touching this window belong to neither panel."))
    return rows
