from collections.abc import Collection
from typing import Protocol

import numpy as np
import pandas as pd

from chiller_forecast.domain.clock import HOUR, WEEK
from chiller_forecast.domain.columns import INDEX, TARGET
from chiller_forecast.domain.features import features_at

MODEL, NAIVE, NONE = "model", "seasonal_naive", "none"


class Forecaster(Protocol):
    @property
    def delays(self) -> Collection[int]: ...

    def predict(self, features: pd.DataFrame, delay_hours: int) -> np.ndarray: ...


def delays(
    readings: pd.Index, targets: pd.DatetimeIndex, publication_delay_hours: int
) -> pd.Series:
    times = pd.DatetimeIndex(readings)
    position = times.searchsorted(targets - (1 + publication_delay_hours) * HOUR, side="right") - 1
    found = position >= 0
    result = np.full(len(targets), np.nan)
    result[found] = np.asarray((targets[found] - times[position[found]]) / HOUR) - 1
    return pd.Series(result, index=targets)


def forecast(
    readings: pd.DataFrame,
    targets: pd.DatetimeIndex,
    model: Forecaster | None,
    *,
    publication_delay_hours: int,
    max_delay_hours: int,
) -> pd.DataFrame:
    targets = targets.rename(INDEX)
    known = readings[readings[TARGET].notna()]
    delay = delays(known.index, targets, publication_delay_hours)
    naive = known[TARGET].reindex(targets - WEEK).to_numpy(dtype=float)
    result = pd.DataFrame(
        {
            "predicted_kw": naive,
            "method": np.where(np.isfinite(naive), NAIVE, NONE),
            "delay_hours": delay,
        },
        index=targets,
    )
    if model is None:
        return result
    for hours in model.delays:
        rows = targets[(delay == hours).to_numpy()]
        if hours <= max_delay_hours and len(rows):
            features = features_at(known, rows, hours)
            result.loc[rows, "predicted_kw"] = model.predict(features, hours)
            result.loc[rows, "method"] = MODEL
    return result
