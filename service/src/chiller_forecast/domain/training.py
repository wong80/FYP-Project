from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Protocol, Self

import numpy as np
import pandas as pd

from chiller_forecast.config import TrainingConfig
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.columns import TARGET
from chiller_forecast.domain.evaluation import Metrics, evaluate
from chiller_forecast.domain.features import build_features, feature_names, hide_lags, observed
from chiller_forecast.domain.forecasting import NONE, Forecaster, forecast
from chiller_forecast.domain.validation import completeness


class Regressor(Protocol):
    def predict(self, features: pd.DataFrame) -> np.ndarray: ...


class Trainer(Protocol):
    def fit(self, features: pd.DataFrame, target: pd.Series) -> Regressor: ...


@dataclass(frozen=True)
class Bundle:
    models: Mapping[int, Regressor]

    @property
    def delays(self) -> tuple[int, ...]:
        return tuple(sorted(self.models))

    def predict(self, features: pd.DataFrame, delay_hours: int) -> np.ndarray:
        rows = features[feature_names(delay_hours)]
        return self.models[delay_hours].predict(rows).clip(min=0)


@dataclass(frozen=True)
class Window:
    start: pd.Timestamp
    holdout_start: pd.Timestamp
    end: pd.Timestamp

    @classmethod
    def ending(cls, end: pd.Timestamp, first: pd.Timestamp, config: TrainingConfig) -> Self:
        oldest = end - pd.Timedelta(days=config.max_history_days)
        return cls(max(first, oldest), end - config.holdout_hours * HOUR, end)


def window_problem(
    index: pd.Index, window: Window, *, min_completeness: float, min_training_hours: int
) -> str | None:
    parts = {
        "training part": (window.start, window.holdout_start),
        "holdout": (window.holdout_start, window.end),
    }
    hours = int(((index >= window.start) & (index < window.holdout_start)).sum())
    if hours < min_training_hours:
        return f"{hours} clean hours before the holdout, need {min_training_hours}"
    for name, (start, end) in parts.items():
        share = completeness(index, start, end)
        if share < min_completeness:
            return f"{name} is {share:.0%} complete, need {min_completeness:.0%}"
    return None


def fit_bundle(
    readings: pd.DataFrame,
    window: Window,
    trainer: Trainer,
    *,
    delays: Collection[int],
    config: TrainingConfig,
) -> Bundle:
    index = readings.index
    known = readings[(index >= window.start) & (index < window.holdout_start)]
    models = {}
    for delay in delays:
        rows = observed(build_features(known, delay))
        features = hide_lags(
            rows[feature_names(delay)],
            delay_hours=delay,
            share=config.hidden_lag_share,
            seed=config.random_state,
        )
        models[delay] = trainer.fit(features, rows[TARGET])
    return Bundle(models)


def examine(
    readings: pd.DataFrame,
    window: Window,
    model: Forecaster | None,
    *,
    publication_delay_hours: int,
    max_delay_hours: int,
) -> Metrics:
    index = pd.DatetimeIndex(readings.index[readings[TARGET].notna()])
    targets = index[(index >= window.holdout_start) & (index < window.end)]

    def issue(forecaster: Forecaster | None) -> pd.DataFrame:
        return forecast(
            readings,
            targets,
            forecaster,
            publication_delay_hours=publication_delay_hours,
            max_delay_hours=max_delay_hours,
        )

    served, naive = issue(model), issue(None)["predicted_kw"]
    issued = (served["method"] != NONE).to_numpy()
    actual = readings.loc[targets[issued], TARGET]
    return evaluate(actual, served["predicted_kw"].to_numpy()[issued], naive[issued])
