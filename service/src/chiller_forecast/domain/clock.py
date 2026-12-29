from datetime import timedelta, timezone

import numpy as np
import pandas as pd

LOCAL_ZONE = timezone(timedelta(hours=8), "MYT")
HOUR = pd.Timedelta(hours=1)
WEEK = pd.Timedelta(days=7)
OPENING_HOUR, LAST_OPEN_HOUR = 9, 22
SATURDAY = 5


def now_local() -> pd.Timestamp:
    return pd.Timestamp.now(tz=LOCAL_ZONE).tz_localize(None)


def hourly_range(start: pd.Timestamp, end: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq=HOUR, inclusive="left")


def is_working_hour(index: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray((index.hour >= OPENING_HOUR) & (index.hour <= LAST_OPEN_HOUR))


def is_weekend(index: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray(index.day_of_week >= SATURDAY)
