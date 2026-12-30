import numpy as np
import pandas as pd

from chiller_forecast.domain.clock import HOUR, is_weekend, is_working_hour
from chiller_forecast.domain.columns import TARGET

NOTEBOOK_FEATURES = (
    "hour",
    "dayofweek",
    "quarter",
    "month",
    "dayofyear",
    "dayofmonth",
    "weekofyear",
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "month_sin",
    "month_cos",
    "is_weekend",
    "is_working_hours",
    "lag_24h",
    "lag_7d",
    "lag_8d",
    "lag_9d",
    "lag_10d",
    "lag_14d",
    "activePowerA_lag1",
    "currentA_lag1",
    "activePowerA_lag2",
    "currentA_lag2",
    "rolling_mean_24h",
    "rolling_std_24h",
    "rolling_mean_7d",
    "rolling_std_7d",
    "diff_24h",
)
INPUTS = (TARGET, "activePowerA", "currentA")
RECENT_READINGS = 3
TARGET_LAGS = {
    "lag_24h": 24,
    "lag_7d": 168,
    "lag_8d": 192,
    "lag_9d": 216,
    "lag_10d": 240,
    "lag_14d": 336,
}
PHASE_A_LAGS = {
    "activePowerA_lag1": ("activePowerA", 168),
    "currentA_lag1": ("currentA", 168),
    "activePowerA_lag2": ("activePowerA", 336),
    "currentA_lag2": ("currentA", 336),
}
LOOKBACK_HOURS = max(TARGET_LAGS.values())
ROLLING_HOURS = {"24h": 24, "7d": 168}
DECIMALS = 6


def recent_lags(delay_hours: int) -> dict[str, int]:
    first = 1 + delay_hours
    return {f"lag_{hours}h": hours for hours in range(first, first + RECENT_READINGS)}


def feature_names(delay_hours: int = 0) -> list[str]:
    return [*NOTEBOOK_FEATURES, *recent_lags(delay_hours)]


def build_features(readings: pd.DataFrame, delay_hours: int = 0) -> pd.DataFrame:
    _check(readings)
    frame = _hourly(readings)
    power = frame[TARGET].astype(float)
    measured = {name: power.shift(hours) for name, hours in TARGET_LAGS.items()}
    measured |= {
        name: frame[column].astype(float).shift(hours)
        for name, (column, hours) in PHASE_A_LAGS.items()
    }
    measured |= {name: power.shift(hours) for name, hours in recent_lags(delay_hours).items()}
    calculated = _calendar(pd.DatetimeIndex(frame.index))
    calculated |= rolling_statistics(power.shift(1 + delay_hours))
    calculated["diff_24h"] = measured["lag_24h"] - measured["lag_7d"]
    rounded = {name: column.round(DECIMALS) for name, column in calculated.items()}
    return frame.assign(**measured, **rounded)


def rolling_statistics(newest: pd.Series, *, missing_hours: int = 0) -> dict[str, pd.Series]:
    columns = {}
    for name, hours in ROLLING_HOURS.items():
        width = hours - missing_hours
        padded = np.concatenate([np.full(width - 1, np.nan), newest])
        windows = np.ma.masked_invalid(np.lib.stride_tricks.sliding_window_view(padded, width))
        columns[f"rolling_mean_{name}"] = windows.mean(axis=1).filled(np.nan)
        columns[f"rolling_std_{name}"] = windows.std(axis=1, ddof=1).filled(np.nan)
    return {name: pd.Series(values, index=newest.index) for name, values in columns.items()}


def features_at(
    readings: pd.DataFrame, targets: pd.DatetimeIndex, delay_hours: int = 0
) -> pd.DataFrame:
    inputs = readings[list(INPUTS)]
    extended = inputs.reindex(inputs.index.union(targets))
    return build_features(extended, delay_hours).loc[targets, feature_names(delay_hours)]


def observed(features: pd.DataFrame) -> pd.DataFrame:
    return features[features[TARGET].notna()]


def hide_lags(features: pd.DataFrame, *, delay_hours: int, share: float, seed: int) -> pd.DataFrame:
    _, *older = recent_lags(delay_hours)
    hidden = features.astype(float)
    random = np.random.default_rng(seed)
    for name in (*TARGET_LAGS, *PHASE_A_LAGS, *older):
        hidden.loc[random.random(len(hidden)) < share, name] = np.nan
    return hidden


def _calendar(index: pd.DatetimeIndex) -> dict[str, pd.Series]:
    hour, weekday, month = index.hour, index.day_of_week, index.month
    values = {
        "hour": hour,
        "dayofweek": weekday,
        "quarter": index.quarter,
        "month": month,
        "dayofyear": index.day_of_year,
        "dayofmonth": index.day,
        "weekofyear": index.isocalendar().week.to_numpy(dtype=int),
        "hour_sin": np.sin(2 * np.pi * hour / 24),
        "hour_cos": np.cos(2 * np.pi * hour / 24),
        "dow_sin": np.sin(2 * np.pi * weekday / 7),
        "dow_cos": np.cos(2 * np.pi * weekday / 7),
        "month_sin": np.sin(2 * np.pi * month / 12),
        "month_cos": np.cos(2 * np.pi * month / 12),
        "is_weekend": is_weekend(index).astype(int),
        "is_working_hours": is_working_hour(index).astype(int),
    }
    return {name: pd.Series(np.asarray(column), index=index) for name, column in values.items()}


def _hourly(readings: pd.DataFrame) -> pd.DataFrame:
    first, last = readings.index.min(), readings.index.max()
    return readings.reindex(pd.date_range(first, last, freq=HOUR, name=readings.index.name))


def _check(readings: pd.DataFrame) -> None:
    missing = [name for name in INPUTS if name not in readings.columns]
    if missing:
        raise KeyError(f"readings lack the columns {missing}")
    index = readings.index
    if not isinstance(index, pd.DatetimeIndex):
        raise TypeError("readings must be indexed by time")
    if not index.is_monotonic_increasing or index.has_duplicates:
        raise ValueError("reading times must be sorted and unique")
    if (index != index.floor(HOUR)).any():
        raise ValueError("reading times must be whole hours")
