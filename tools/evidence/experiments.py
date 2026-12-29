from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from chiller_forecast.adapters.trainers import model_kind
from chiller_forecast.config import Guardrails, TrainingConfig
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.columns import PHASE_CURRENTS, TARGET
from chiller_forecast.domain.features import (
    NOTEBOOK_FEATURES,
    build_features,
    observed,
    recent_lags,
)
from chiller_forecast.domain.forecasting import Forecaster
from chiller_forecast.domain.gates import judge
from chiller_forecast.domain.training import Bundle, Regressor, Window, examine, fit_bundle
from chiller_forecast.domain.validation import History, Verdict, find_gaps, validate

ON_TIME = 0
LATEST_DELAY = 6
HIDDEN_SHARES = (0.0, 0.05, 0.1, 0.2)
SEEDS = (42, 43, 44)
MISSING_LAG = "lag_2h"
MINUTE = "%Y-%m-%d %H:%M"


@dataclass(frozen=True)
class OnTimeModel:
    bundle: Bundle
    late: Mapping[int, pd.DataFrame]

    @property
    def delays(self) -> Collection[int]:
        return tuple(self.late)

    def predict(self, features: pd.DataFrame, delay_hours: int) -> np.ndarray:
        return self.bundle.predict(self.late[delay_hours].loc[features.index], ON_TIME)


@dataclass(frozen=True)
class NotebookModel:
    model: Regressor
    delays: Collection[int] = (ON_TIME,)

    def predict(self, features: pd.DataFrame, delay_hours: int) -> np.ndarray:
        return self.model.predict(features[list(NOTEBOOK_FEATURES)]).clip(min=0)


@dataclass(frozen=True)
class OneReadingMissing:
    bundle: Bundle
    delays: Collection[int] = (ON_TIME,)

    def predict(self, features: pd.DataFrame, delay_hours: int) -> np.ndarray:
        return self.bundle.predict(features.assign(**{MISSING_LAG: np.nan}), delay_hours)


def describe_dataset(readings: pd.DataFrame) -> dict[str, Any]:
    gaps = find_gaps(readings.index, readings.index)
    times = gaps.assign(
        gap_start=gaps["gap_start"].dt.strftime(MINUTE), gap_end=gaps["gap_end"].dt.strftime(MINUTE)
    )
    power, currents = readings[TARGET], readings[list(PHASE_CURRENTS)]
    return {
        "rows": len(readings),
        "first": readings.index[0].strftime(MINUTE),
        "last": readings.index[-1].strftime(MINUTE),
        "missing_hours": int(gaps["missing_hours"].sum()),
        "gaps": times.to_dict("records"),
        "lowest_power_kw": float(power.min()),
        "mean_power_kw": float(power.mean()),
        "highest_power_kw": float(power.max()),
        "mean_current_a": float(currents.to_numpy().mean()),
        "highest_current_a": float(currents.to_numpy().max()),
    }


def judge_readings(readings: pd.DataFrame, guardrails: Guardrails) -> Verdict:
    now = readings.index[-1] + HOUR
    return validate(readings, history=History.of(), now=now, config=guardrails.validation)


def describe_validation(readings: pd.DataFrame, guardrails: Guardrails) -> dict[str, Any]:
    verdict = judge_readings(readings, guardrails)
    return {
        "clean_rows": len(verdict.clean),
        "quarantined": _counts(verdict.quarantine["reason"]),
        "missing_hours": verdict.gap_hours,
        "flagged": _counts(verdict.flags["check"]),
    }


def late_features(readings: pd.DataFrame, delay_hours: int) -> pd.DataFrame:
    features = build_features(readings).astype(float)
    newest = features[TARGET].shift(1 + delay_hours)
    for name, hours in {"24h": 24, "7d": 168}.items():
        window = newest.rolling(hours - delay_hours, min_periods=1)
        features[f"rolling_mean_{name}"] = window.mean()
        features[f"rolling_std_{name}"] = window.std()
    for name, hours in recent_lags(ON_TIME).items():
        if hours <= delay_hours:
            features[name] = np.nan
    return features


def compare_forecasters(
    readings: pd.DataFrame, guardrails: Guardrails, window: Window
) -> dict[str, Any]:
    config = guardrails.training
    late = {delay: late_features(readings, delay) for delay in range(LATEST_DELAY + 1)}
    own = _fit(readings, window, config, late)
    plain = _fit(readings, window, _hiding(config, 0.0), [ON_TIME])
    naive = examine(readings, window, None, publication_delay_hours=0, max_delay_hours=0)
    return {
        "start": str(window.holdout_start.date()),
        "hours": naive.rows,
        "same_hour_last_week": naive.naive_mae,
        "notebook_features": _error(readings, window, _notebook_model(readings, window, config)),
        "own_model": {str(delay): _error(readings, window, own, delay) for delay in late},
        "on_time_model": {
            str(delay): _error(readings, window, OnTimeModel(plain, late), delay) for delay in late
        },
        "hidden_lags": {
            str(share): _hidden_lag_errors(readings, window, _hiding(config, share))
            for share in HIDDEN_SHARES
        },
    }


def examine_first_model(
    readings: pd.DataFrame, guardrails: Guardrails, window: Window
) -> dict[str, Any]:
    model = _fit(readings, window, guardrails.training, [ON_TIME])
    metrics = examine(readings, window, model, publication_delay_hours=0, max_delay_hours=0)
    gates = judge(metrics, None, float(readings[TARGET].max()), guardrails.gates)
    return metrics.flat() | {"gates": {gate.id: gate.passed for gate in gates}}


def error_of_packaged_plan(
    readings: pd.DataFrame, config: TrainingConfig, window: Window
) -> dict[str, Any]:
    error = _error(readings, window, _fit(readings, window, config, [ON_TIME]))
    return {"start": str(window.holdout_start.date()), "mae": error}


def _hidden_lag_errors(
    readings: pd.DataFrame, window: Window, config: TrainingConfig
) -> dict[str, float]:
    seeds = SEEDS if config.hidden_lag_share else SEEDS[:1]
    bundles = [
        _fit(readings, window, config.model_copy(update={"random_state": seed}), [ON_TIME])
        for seed in seeds
    ]
    return {
        "complete": float(np.mean([_error(readings, window, bundle) for bundle in bundles])),
        "one_missing": float(
            np.mean([_error(readings, window, OneReadingMissing(bundle)) for bundle in bundles])
        ),
    }


def _notebook_model(
    readings: pd.DataFrame, window: Window, config: TrainingConfig
) -> NotebookModel:
    known = readings[(readings.index >= window.start) & (readings.index < window.holdout_start)]
    rows = observed(build_features(known))
    trainer = model_kind(config.trainer).trainer(config)
    return NotebookModel(trainer.fit(rows[list(NOTEBOOK_FEATURES)], rows[TARGET]))


def _fit(
    readings: pd.DataFrame, window: Window, config: TrainingConfig, delays: Collection[int]
) -> Bundle:
    trainer = model_kind(config.trainer).trainer(config)
    return fit_bundle(readings, window, trainer, delays=delays, config=config)


def _error(
    readings: pd.DataFrame, window: Window, model: Forecaster, delay_hours: int = ON_TIME
) -> float:
    metrics = examine(
        readings,
        window,
        model,
        publication_delay_hours=delay_hours,
        max_delay_hours=LATEST_DELAY,
    )
    return metrics.mae


def _hiding(config: TrainingConfig, share: float) -> TrainingConfig:
    return config.model_copy(update={"hidden_lag_share": share})


def _counts(values: pd.Series) -> dict[str, int]:
    return {str(name): int(count) for name, count in sorted(values.value_counts().items())}
