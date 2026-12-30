import numpy as np
import pandas as pd
import pytest

from chiller_forecast.config import Guardrails, TrainingConfig
from chiller_forecast.domain.columns import TARGET
from chiller_forecast.domain.features import build_features, feature_names, observed
from chiller_forecast.domain.forecasting import forecast
from chiller_forecast.domain.training import Bundle, Window, examine, fit_bundle, window_problem
from service.tests.support import make_readings

HOUR = pd.Timedelta(hours=1)
CONFIG: TrainingConfig = Guardrails.load().training


class NewestReading:
    def __init__(self, features: pd.DataFrame, target: pd.Series) -> None:
        self.features, self.target = features, target
        self.newest = features.columns[-3]

    def predict(self, features: pd.DataFrame) -> np.ndarray:
        return features[self.newest].to_numpy(dtype=float)


class Recorder:
    def __init__(self) -> None:
        self.seen: list[NewestReading] = []

    def fit(self, features: pd.DataFrame, target: pd.Series) -> NewestReading:
        self.seen.append(NewestReading(features, target))
        return self.seen[-1]


def window(readings: pd.DataFrame, holdout_hours: int = 168) -> Window:
    end = readings.index[-1] + HOUR
    return Window(readings.index[0], end - holdout_hours * HOUR, end)


@pytest.mark.proves("T1")
def test_the_trainer_never_sees_the_holdout(readings: pd.DataFrame) -> None:
    split, trainer = window(readings), Recorder()
    fit_bundle(readings, split, trainer, delays=[0, 1], config=CONFIG)
    assert len(trainer.seen) == 2
    for seen in trainer.seen:
        assert seen.features.index.max() == split.holdout_start - HOUR
        assert seen.target.index.equals(seen.features.index)
    changed = readings.copy()
    changed.loc[changed.index >= split.holdout_start, TARGET] *= 5
    again = Recorder()
    fit_bundle(changed, split, again, delays=[0, 1], config=CONFIG)
    for first, second in zip(trainer.seen, again.seen, strict=True):
        pd.testing.assert_frame_equal(first.features, second.features)
        pd.testing.assert_series_equal(first.target, second.target)


@pytest.mark.proves("ADR-0004")
def test_every_delay_gets_a_model_with_its_own_features(readings: pd.DataFrame) -> None:
    trainer = Recorder()
    bundle = fit_bundle(readings, window(readings), trainer, delays=[2, 0, 1], config=CONFIG)
    assert bundle.delays == (0, 1, 2)
    for delay in bundle.delays:
        model = bundle.models[delay]
        assert isinstance(model, NewestReading)
        assert list(model.features.columns) == feature_names(delay)


@pytest.mark.proves("D9")
def test_hours_without_a_reading_are_never_training_targets(readings: pd.DataFrame) -> None:
    trainer = Recorder()
    held = readings.drop(readings.index[50:60])
    fit_bundle(held, window(held), trainer, delays=[0], config=CONFIG)
    assert trainer.seen[0].target.notna().all()
    assert not set(readings.index[50:60]) & set(trainer.seen[0].target.index)


def test_some_lags_are_hidden_while_training(readings: pd.DataFrame) -> None:
    trainer = Recorder()
    fit_bundle(readings, window(readings), trainer, delays=[0], config=CONFIG)
    complete = observed(build_features(readings))[feature_names()]
    seen = trainer.seen[0].features
    hidden = seen.isna() & complete.loc[seen.index].notna()
    assert hidden["lag_24h"].mean() == pytest.approx(CONFIG.hidden_lag_share, abs=0.05)
    assert not hidden["lag_1h"].any()


def test_forecasts_are_never_negative(readings: pd.DataFrame) -> None:
    class Negative:
        def predict(self, features: pd.DataFrame) -> np.ndarray:
            return np.full(len(features), -5.0)

    rows = build_features(readings)
    assert (Bundle({0: Negative()}).predict(rows, 0) == 0).all()


@pytest.mark.proves("T2")
def test_the_holdout_is_judged_exactly_as_it_would_have_been_served(
    readings: pd.DataFrame,
) -> None:
    held = readings.drop(readings.index[[400, 401, 402, 403, 410]])
    split = window(held)
    bundle = fit_bundle(held, split, Recorder(), delays=[0, 1, 2], config=CONFIG)
    metrics = examine(held, split, bundle, publication_delay_hours=0, max_delay_hours=2)
    targets = pd.DatetimeIndex(held.index[held.index >= split.holdout_start])
    served = forecast(held, targets, bundle, publication_delay_hours=0, max_delay_hours=2)
    assert set(served["method"]) == {"model", "seasonal_naive"}
    error = (held.loc[targets, TARGET] - served["predicted_kw"]).abs()
    assert metrics.mae == pytest.approx(error.mean())
    assert metrics.rows == len(targets)
    later = examine(held, split, bundle, publication_delay_hours=1, max_delay_hours=2)
    assert later.mae > metrics.mae


def test_hours_nobody_could_forecast_are_left_out_of_the_judgement() -> None:
    readings = make_readings(hours=200)
    split = Window(readings.index[0], readings.index[160], readings.index[-1] + HOUR)
    metrics = examine(readings, split, None, publication_delay_hours=0, max_delay_hours=2)
    assert metrics.rows == 200 - 168
    assert metrics.mae == pytest.approx(metrics.naive_mae)


@pytest.mark.proves("T5")
def test_the_window_grows_with_the_data_up_to_a_limit() -> None:
    first, end = pd.Timestamp("2024-01-01"), pd.Timestamp("2025-01-01")
    growing = Window.ending(end, first, CONFIG)
    assert growing == Window(first, end - CONFIG.holdout_hours * HOUR, end)
    capped = Window.ending(pd.Timestamp("2030-01-01"), first, CONFIG)
    assert capped.start == pd.Timestamp("2030-01-01") - pd.Timedelta(days=CONFIG.max_history_days)


@pytest.mark.proves("D10")
def test_a_window_with_too_many_holes_is_refused() -> None:
    readings = make_readings(24 * 120)
    split = Window.ending(readings.index[-1] + HOUR, readings.index[0], CONFIG)
    check = {"min_completeness": 0.9, "min_training_hours": 1000}
    assert window_problem(readings.index, split, **check) is None
    holes = readings.index[100:500]
    assert "training part" in str(window_problem(readings.index.drop(holes), split, **check))
    recent = readings.index[-60:-10]
    problem = str(window_problem(readings.index.drop(recent), split, **check))
    assert "holdout" in problem
    assert "85%" in problem


def test_a_window_with_too_little_history_is_refused() -> None:
    readings = make_readings(24 * 30)
    split = Window.ending(readings.index[-1] + HOUR, readings.index[0], CONFIG)
    problem = window_problem(
        readings.index, split, min_completeness=0.9, min_training_hours=CONFIG.min_training_hours
    )
    assert "384 clean hours" in str(problem)


@pytest.mark.proves("D10")
def test_a_window_exactly_as_complete_as_required_is_accepted() -> None:
    index = pd.date_range("2024-01-01", periods=1400, freq="h")
    split = Window(index[0], index[1000], index[-1] + HOUR)
    exact = index.drop(index[500:600]).drop(index[1200:1240])
    needed = {"min_completeness": 0.9, "min_training_hours": 900}
    assert window_problem(exact, split, **needed) is None
    assert "899 clean hours" in str(window_problem(exact.drop(index[0]), split, **needed))
    needed["min_training_hours"] = 1
    assert "training part" in str(window_problem(exact.drop(index[0]), split, **needed))
    assert "holdout" in str(window_problem(exact.drop(index[1399]), split, **needed))


def test_readings_after_the_holdout_do_not_change_the_judgement(readings: pd.DataFrame) -> None:
    split = Window(readings.index[0], readings.index[300], readings.index[400])
    limits = {"publication_delay_hours": 0, "max_delay_hours": 2}
    assert examine(readings, split, None, **limits) == examine(
        readings.iloc[:400], split, None, **limits
    )
