import numpy as np
import pandas as pd
import pytest
from tools.evidence.experiments import (
    LATEST_DELAY,
    compare_forecasters,
    describe_dataset,
    describe_validation,
    late_features,
)

from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.columns import INDEX
from chiller_forecast.domain.features import feature_names, features_at
from chiller_forecast.jobs.backtest import backtest, holdout_windows
from service.tests.support import make_readings


def quick(guardrails: Guardrails) -> Guardrails:
    engine = guardrails.training.lightgbm.model_copy(update={"num_iterations": 8})
    training = guardrails.training.model_copy(
        update={"lightgbm": engine, "holdout_hours": 48, "min_training_hours": 336}
    )
    return guardrails.model_copy(update={"training": training})


@pytest.fixture(scope="module")
def guardrails() -> Guardrails:
    return quick(Guardrails.load())


@pytest.fixture(scope="module")
def readings() -> pd.DataFrame:
    return make_readings(24 * 40, weather_kw=60)


@pytest.mark.parametrize("delay", [0, 1, 4])
def test_late_features_equal_those_seen_before_the_late_readings_arrive(
    readings: pd.DataFrame, delay: int
) -> None:
    names = feature_names()
    late = late_features(readings, delay)[names]
    for target in readings.index[[400, 555, 830]]:
        arrived = readings[readings.index < target - delay * HOUR]
        seen = features_at(arrived, pd.DatetimeIndex([target]))
        pd.testing.assert_frame_equal(late.loc[[target]], seen, check_dtype=False, check_freq=False)


def test_the_served_error_is_the_one_the_backtest_command_reports(
    readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    window = holdout_windows(readings, guardrails, 1)[0]
    found = compare_forecasters(readings, guardrails, window)
    [expected] = backtest(readings, guardrails, windows=1, delays=[0, 1, 2])
    assert found["start"] == str(expected.holdout_start.date())
    assert found["same_hour_last_week"] == pytest.approx(expected.naive_mae)
    for delay in (0, 1, 2):
        assert found["own_model"][str(delay)] == pytest.approx(expected.model_mae[delay])


def test_every_comparison_covers_the_same_delays_and_shares(
    readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    window = holdout_windows(readings, guardrails, 1)[0]
    found = compare_forecasters(readings, guardrails, window)
    delays = [str(delay) for delay in range(LATEST_DELAY + 1)]
    assert list(found["own_model"]) == list(found["on_time_model"]) == delays
    assert found["on_time_model"]["0"] == pytest.approx(found["hidden_lags"]["0.0"]["complete"])
    assert set(found["hidden_lags"]) == {"0.0", "0.05", "0.1", "0.2"}
    assert all(
        set(errors) == {"complete", "one_missing"} for errors in found["hidden_lags"].values()
    )
    numbers = [found["notebook_features"], *found["own_model"].values()]
    assert np.isfinite(numbers).all()


def test_windows_go_back_in_steps_of_one_holdout(
    readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    first, second = holdout_windows(readings, guardrails, 2)
    assert first.end == readings.index[-1] + HOUR
    assert second.end == first.holdout_start
    assert first.end - first.holdout_start == 48 * HOUR


def test_the_dataset_description_counts_gaps_and_extremes() -> None:
    readings = make_readings(48).drop(pd.date_range("2024-03-04 05:00", periods=3, freq="h"))
    facts = describe_dataset(readings)
    assert (facts["rows"], facts["missing_hours"]) == (45, 3)
    assert facts["gaps"] == [
        {"start": "2024-03-04 05:00", "end": "2024-03-04 07:00", "missing_hours": 3}
    ]
    assert (facts["first"], facts["last"]) == ("2024-03-04 00:00", "2024-03-05 23:00")
    assert facts["highest_power_kw"] == pytest.approx(readings["activePowerT"].max())


def test_the_validation_description_counts_each_reason(guardrails: Guardrails) -> None:
    readings = make_readings(24 * 30)
    readings.iloc[100, readings.columns.get_loc("voltageA")] = 20.0
    readings.iloc[200, readings.columns.get_loc("activePowerT")] += 9
    facts = describe_validation(readings.rename_axis(INDEX), guardrails)
    assert facts["quarantined"] == {
        "phase_sum_mismatch": 1,
        "phase_voltage_out_of_range;power_exceeds_apparent": 1,
    }
    assert facts["clean_rows"] == 24 * 30 - 2
    assert facts["missing_hours"] == 2
