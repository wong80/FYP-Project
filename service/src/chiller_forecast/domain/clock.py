from datetime import timedelta, timezone

import pandas as pd

LOCAL_ZONE = timezone(timedelta(hours=8), "MYT")
HOUR = pd.Timedelta(hours=1)
WEEK = pd.Timedelta(days=7)


def now_local() -> pd.Timestamp:
    return pd.Timestamp.now(tz=LOCAL_ZONE).tz_localize(None)


def hourly_range(start: pd.Timestamp, end: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq=HOUR, inclusive="left")
