from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd

from chiller_forecast.config import FirebaseConfig
from chiller_forecast.domain.clock import HOUR, LOCAL_ZONE
from chiller_forecast.domain.columns import INDEX, PHASE_POWERS, READING_COLUMNS, TARGET
from chiller_forecast.domain.validation import empty_readings

QUANTITIES = {"voltage": "voltage", "current": "current", "power": "activePower"}
FIELDS = {
    f"{quantity}{number}": f"{column}{phase}"
    for quantity, column in QUANTITIES.items()
    for number, phase in enumerate("ABC", start=1)
}
LEGACY_TIME = "%d/%m/%Y %H:%M:%S"
MALAYSIA = "+08:00"
TIME_BETWEEN_SAMPLES = pd.Timedelta(minutes=1)


def read_samples(records: Iterable[Mapping[str, Any] | None]) -> pd.DataFrame:
    return samples_in(pd.DataFrame.from_records([record for record in records if record]))


def samples_in(table: pd.DataFrame) -> pd.DataFrame:
    moments = table.reindex(columns=["timestamp", "epoch"])
    times = _local_times(moments["timestamp"]).fillna(_from_epoch(moments["epoch"]))
    values: pd.DataFrame = table.reindex(columns=list(FIELDS)).apply(pd.to_numeric, errors="coerce")
    samples = values.rename(columns=FIELDS).set_axis(pd.DatetimeIndex(times, name=INDEX))
    samples = samples[samples.index.notna()].sort_index(kind="stable")
    return samples[~samples.index.duplicated(keep="first")]


def hourly_readings(
    samples: pd.DataFrame, config: FirebaseConfig, now: pd.Timestamp
) -> pd.DataFrame:
    arrived = samples[samples.index <= now]
    times = pd.DatetimeIndex(arrived.index)
    ended = min(now, times.max() + TIME_BETWEEN_SAMPLES).floor(HOUR)
    complete = arrived[arrived.notna().all(axis=1) & (times < ended)]
    if complete.empty:
        return empty_readings()
    hours = complete.groupby(pd.DatetimeIndex(complete.index).floor(HOUR))
    means = hours.mean()[hours.size() >= config.min_samples_per_hour]
    means[list(PHASE_POWERS)] /= config.power_unit_divisor
    means[TARGET] = means[list(PHASE_POWERS)].sum(axis=1)
    return means.reindex(columns=list(READING_COLUMNS)).rename_axis(INDEX)


def _local_times(cells: pd.Series) -> pd.Series:
    texts = cells.astype(str)
    legacy = pd.to_datetime(texts, format=LEGACY_TIME, errors="coerce")
    current = texts.where(texts.str.endswith(MALAYSIA))
    iso = pd.to_datetime(current.str.removesuffix(MALAYSIA), format="ISO8601", errors="coerce")
    return legacy.fillna(iso)


def _from_epoch(cells: pd.Series) -> pd.Series:
    seconds = pd.to_numeric(cells, errors="coerce")
    moments = pd.to_datetime(seconds, unit="s", utc=True, errors="coerce")
    return moments.dt.tz_convert(LOCAL_ZONE).dt.tz_localize(None)
