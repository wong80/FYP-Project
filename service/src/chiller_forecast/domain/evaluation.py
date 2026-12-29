from collections.abc import Callable
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

SEGMENTS: dict[str, Callable[[pd.DatetimeIndex], np.ndarray]] = {
    "working_hours": lambda index: np.asarray((index.hour >= 9) & (index.hour <= 22)),
    "off_hours": lambda index: np.asarray((index.hour < 9) | (index.hour > 22)),
    "weekday": lambda index: np.asarray(index.day_of_week < 5),
    "weekend": lambda index: np.asarray(index.day_of_week >= 5),
}


@dataclass(frozen=True)
class Metrics:
    rows: int
    mae: float
    rmse: float
    r2: float
    bias: float
    naive_mae: float
    mae_where_naive: float
    lowest: float
    highest: float
    segments: dict[str, float]

    def flat(self) -> dict[str, float]:
        values = asdict(self)
        segments = values.pop("segments")
        return values | {f"mae_{name}": value for name, value in segments.items()}


def evaluate(actual: pd.Series, predicted: np.ndarray, naive: pd.Series) -> Metrics:
    truth = actual.to_numpy(dtype=float)
    error = truth - predicted
    baseline = naive.to_numpy(dtype=float)
    comparable = np.isfinite(baseline)
    spread = float(((truth - truth.mean()) ** 2).sum())
    index = pd.DatetimeIndex(actual.index)
    return Metrics(
        rows=len(truth),
        mae=_mean(np.abs(error)),
        rmse=float(np.sqrt(_mean(error**2))),
        r2=1 - float((error**2).sum()) / spread if spread else float("nan"),
        bias=_mean(error),
        naive_mae=_mean(np.abs(truth - baseline)[comparable]),
        mae_where_naive=_mean(np.abs(error)[comparable]),
        lowest=float(predicted.min()),
        highest=float(predicted.max()),
        segments={name: _mean(np.abs(error)[rule(index)]) for name, rule in SEGMENTS.items()},
    )


def _mean(values: np.ndarray) -> float:
    return float(values.mean()) if len(values) else float("nan")
