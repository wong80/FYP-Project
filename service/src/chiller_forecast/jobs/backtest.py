from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import pandas as pd

from chiller_forecast.adapters.trainers import model_kind
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.training import Window, examine, fit_bundle, window_problem
from chiller_forecast.domain.validation import History, validate


@dataclass(frozen=True)
class BacktestWindow:
    holdout_start: pd.Timestamp
    rows: int
    naive_mae: float
    model_mae: Mapping[int, float]


def backtest(
    readings: pd.DataFrame, guardrails: Guardrails, *, windows: int, delays: Sequence[int]
) -> list[BacktestWindow]:
    now = readings.index[-1] + HOUR
    rules = guardrails.validation
    clean = validate(readings, history=History.of(), now=now, config=rules).clean
    return [
        _test(clean, window, guardrails, delays)
        for window in holdout_windows(clean, guardrails, windows)
    ]


def holdout_windows(readings: pd.DataFrame, guardrails: Guardrails, count: int) -> list[Window]:
    config = guardrails.training
    end = readings.index[-1] + HOUR
    windows = [
        Window.ending(end - number * config.holdout_hours * HOUR, readings.index[0], config)
        for number in range(count)
    ]
    for number, window in enumerate(windows, start=1):
        problem = window_problem(
            readings.index,
            window,
            min_completeness=guardrails.validation.min_completeness,
            min_training_hours=config.min_training_hours,
        )
        if problem is not None:
            raise ValueError(f"window {number} cannot be tested: {problem}")
    return windows


def _test(
    readings: pd.DataFrame, window: Window, guardrails: Guardrails, delays: Sequence[int]
) -> BacktestWindow:
    trainer = model_kind(guardrails.training.trainer).trainer(guardrails.training)
    bundle = fit_bundle(readings, window, trainer, delays=delays, config=guardrails.training)
    results = {
        delay: examine(
            readings,
            window,
            bundle,
            publication_delay_hours=delay,
            max_delay_hours=max(delays),
        )
        for delay in delays
    }
    first = results[delays[0]]
    errors = {delay: metrics.mae for delay, metrics in results.items()}
    return BacktestWindow(window.holdout_start, first.rows, first.naive_mae, errors)
