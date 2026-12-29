import pandas as pd
import pytest

from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.jobs.backtest import backtest
from service.tests.support import make_readings


@pytest.fixture(scope="module")
def history() -> pd.DataFrame:
    return make_readings(24 * 130, weather_kw=60)


@pytest.mark.proves("T1")
def test_windows_step_back_in_time_without_overlap(
    history: pd.DataFrame, guardrails: Guardrails
) -> None:
    results = backtest(history, guardrails, windows=2, delays=[0, 1])
    end = history.index[-1] + HOUR
    assert [result.holdout_start for result in results] == [end - 336 * HOUR, end - 672 * HOUR]
    for result in results:
        assert list(result.model_mae) == [0, 1]
        assert result.model_mae[0] < result.model_mae[1] < result.naive_mae
        assert result.rows == 336


def test_a_backtest_ignores_the_readings_that_training_would_never_see(
    history: pd.DataFrame, guardrails: Guardrails
) -> None:
    broken = history.copy()
    broken.loc[history.index[2000:2400:50], "voltageA"] = 20.0
    without = history.drop(history.index[2000:2400:50])
    [seen] = backtest(broken, guardrails, windows=1, delays=[0])
    assert [seen] == backtest(without, guardrails, windows=1, delays=[0])
    assert [seen] != backtest(history, guardrails, windows=1, delays=[0])


def test_the_same_question_gets_the_same_answer(
    history: pd.DataFrame, guardrails: Guardrails
) -> None:
    first = backtest(history, guardrails, windows=1, delays=[0])
    assert first == backtest(history, guardrails, windows=1, delays=[0])


def test_asking_for_more_windows_than_the_history_holds_is_an_error(
    history: pd.DataFrame, guardrails: Guardrails
) -> None:
    with pytest.raises(ValueError, match="window 4"):
        backtest(history, guardrails, windows=5, delays=[0])
