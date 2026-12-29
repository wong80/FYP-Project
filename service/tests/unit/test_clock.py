from datetime import UTC, datetime

import pandas as pd

from chiller_forecast.domain.clock import LOCAL_ZONE, hourly_range, now_local


def test_local_time_is_eight_hours_ahead_of_utc_all_year() -> None:
    for month in (1, 7):
        moment = pd.Timestamp(2024, month, 1, tz="UTC").tz_convert(LOCAL_ZONE)
        assert moment.hour == 8


def test_now_is_malaysian_time_without_a_zone() -> None:
    now = now_local()
    assert now.tz is None
    expected = pd.Timestamp(datetime.now(UTC)).tz_localize(None) + pd.Timedelta(hours=8)
    assert abs(expected - now) < pd.Timedelta(minutes=1)


def test_a_range_of_hours_leaves_out_its_end() -> None:
    start = pd.Timestamp("2024-03-04 22:00")
    assert [at.hour for at in hourly_range(start, start + pd.Timedelta(hours=3))] == [22, 23, 0]
