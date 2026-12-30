import numpy as np
import pandas as pd
import pytest

from chiller_forecast.domain.columns import TARGET
from chiller_forecast.domain.forecasting import MODEL, NAIVE, NONE, delays, forecast
from service.tests.support import make_readings

HOUR = pd.Timedelta(hours=1)


class NewestReading:
    delays = (0, 1, 2)

    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def predict(self, features: pd.DataFrame, delay_hours: int) -> np.ndarray:
        self.calls.append((delay_hours, len(features)))
        return features[f"lag_{1 + delay_hours}h"].to_numpy(dtype=float)


def test_delay_counts_the_hours_the_newest_reading_is_late(readings: pd.DataFrame) -> None:
    target = pd.DatetimeIndex([readings.index[-1] + HOUR])
    assert delays(readings.index, target, 0).tolist() == [0]
    assert delays(readings.index[:-3], target, 0).tolist() == [3]
    assert np.isnan(delays(readings.index[:0], target, 0).iloc[0])


def test_a_source_that_publishes_late_is_never_on_time(readings: pd.DataFrame) -> None:
    target = pd.DatetimeIndex([readings.index[-1] + HOUR])
    assert delays(readings.index, target, 1).tolist() == [1]
    assert delays(readings.index[:-1], target, 1).tolist() == [1]
    assert delays(readings.index[:-2], target, 1).tolist() == [2]


@pytest.mark.proves("ADR-0004")
def test_each_hour_uses_the_model_trained_for_its_delay(readings: pd.DataFrame) -> None:
    model = NewestReading()
    held = readings.drop(readings.index[450:452])
    targets = readings.index[448:455]
    result = forecast(held, targets, model, publication_delay_hours=0, max_delay_hours=2)
    assert result["delay_hours"].tolist() == [0, 0, 0, 1, 2, 0, 0]
    assert set(result["method"]) == {MODEL}
    assert sorted(model.calls) == [(0, 5), (1, 1), (2, 1)]
    for at, row in result.iterrows():
        newest = at - (1 + row["delay_hours"]) * HOUR
        assert row["predicted_kw"] == readings.loc[newest, TARGET]


@pytest.mark.proves("ADR-0004", "M4")
def test_readings_that_are_too_old_mean_same_hour_last_week(readings: pd.DataFrame) -> None:
    target = pd.DatetimeIndex([readings.index[-1] + HOUR])
    stale = readings.iloc[:-3]
    result = forecast(stale, target, NewestReading(), publication_delay_hours=0, max_delay_hours=2)
    assert result["method"].tolist() == [NAIVE]
    assert result["delay_hours"].tolist() == [3]
    assert result["predicted_kw"].iloc[0] == readings.loc[target[0] - 168 * HOUR, TARGET]


def test_without_a_model_every_hour_is_same_hour_last_week(readings: pd.DataFrame) -> None:
    targets = readings.index[200:210]
    result = forecast(readings, targets, None, publication_delay_hours=0, max_delay_hours=2)
    assert set(result["method"]) == {NAIVE}
    expected = readings[TARGET].shift(168).loc[targets]
    np.testing.assert_array_equal(result["predicted_kw"], expected)


def test_nothing_is_invented_when_last_week_is_missing_too() -> None:
    readings = make_readings(hours=48)
    target = pd.DatetimeIndex([readings.index[-1] + 9 * HOUR])
    result = forecast(readings, target, None, publication_delay_hours=0, max_delay_hours=2)
    assert result["method"].tolist() == [NONE]
    assert np.isnan(result["predicted_kw"].iloc[0])


def test_a_model_that_knows_fewer_delays_is_not_used_beyond_them(readings: pd.DataFrame) -> None:
    model = NewestReading()
    model.delays = (0,)
    target = pd.DatetimeIndex([readings.index[-1] + HOUR])
    late = forecast(readings.iloc[:-1], target, model, publication_delay_hours=0, max_delay_hours=2)
    assert late["method"].tolist() == [NAIVE]


@pytest.mark.proves("T2")
def test_replaying_many_hours_equals_forecasting_them_one_at_a_time(
    readings: pd.DataFrame,
) -> None:
    held = readings.drop(readings.index[[430, 431, 440, 441, 442, 443, 444]])
    targets = readings.index[420:460]
    together = forecast(
        held, targets, NewestReading(), publication_delay_hours=1, max_delay_hours=2
    )
    single = [
        forecast(
            held[held.index < at],
            pd.DatetimeIndex([at]),
            NewestReading(),
            publication_delay_hours=1,
            max_delay_hours=2,
        )
        for at in targets
    ]
    pd.testing.assert_frame_equal(together, pd.concat(single), check_freq=False)


def test_a_single_reading_is_enough_to_forecast_the_next_hour(readings: pd.DataFrame) -> None:
    target = pd.DatetimeIndex([readings.index[1]])
    result = forecast(
        readings.iloc[:1], target, NewestReading(), publication_delay_hours=0, max_delay_hours=2
    )
    assert result["method"].tolist() == [MODEL]
    assert result["predicted_kw"].tolist() == [readings[TARGET].iloc[0]]


@pytest.mark.proves("ADR-0004")
def test_the_limit_counts_even_for_a_model_that_knows_longer_delays(readings: pd.DataFrame) -> None:
    target = pd.DatetimeIndex([readings.index[-1] + HOUR])
    methods = [
        forecast(
            readings.iloc[: len(readings) - late],
            target,
            NewestReading(),
            publication_delay_hours=0,
            max_delay_hours=1,
        )["method"].item()
        for late in (0, 1, 2)
    ]
    assert methods == [MODEL, MODEL, NAIVE]
