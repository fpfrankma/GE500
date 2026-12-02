from datetime import datetime, timedelta, timezone

import pytest

from ge500.ingest import timestamps as ts


def dt(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_from_unix_is_utc_aware():
    out = ts.from_unix(1788897600)
    assert out.tzinfo is not None
    assert out == dt(2026, 9, 8, 20, 0)
    assert ts.to_unix(out) == 1788897600


def test_to_unix_rejects_naive():
    with pytest.raises(ValueError):
        ts.to_unix(datetime(2026, 9, 8, 4, 0))


def test_floor_hour_and_day_normalize_to_utc():
    est = timezone(timedelta(hours=-5))
    local = datetime(2026, 9, 8, 1, 30, 45, tzinfo=est)  # 06:30:45 UTC
    assert ts.floor_hour(local) == dt(2026, 9, 8, 6, 0)
    assert ts.floor_day(local) == dt(2026, 9, 8)


def test_prev_completed_hour_respects_finalize_delay():
    # 12:07 -> the 11:00 hour closed at 12:00 and 5min delay has passed
    assert ts.prev_completed_hour(dt(2026, 9, 8, 12, 7)) == dt(2026, 9, 8, 11, 0)
    # 12:02 -> too soon to trust 11:00; fall back to 10:00
    assert ts.prev_completed_hour(dt(2026, 9, 8, 12, 2)) == dt(2026, 9, 8, 10, 0)


def test_prev_completed_day_respects_finalize_delay():
    assert ts.prev_completed_day(dt(2026, 9, 8, 0, 25)) == dt(2026, 9, 7)
    assert ts.prev_completed_day(dt(2026, 9, 8, 0, 10)) == dt(2026, 9, 6)


def test_hour_range_inclusive():
    hours = ts.hour_range(dt(2026, 9, 8, 10), dt(2026, 9, 8, 13))
    assert hours == [dt(2026, 9, 8, 10), dt(2026, 9, 8, 11), dt(2026, 9, 8, 12), dt(2026, 9, 8, 13)]
