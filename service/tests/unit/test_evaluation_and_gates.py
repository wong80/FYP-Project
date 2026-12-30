import numpy as np
import pandas as pd
import pytest

from chiller_forecast.config import GateConfig, Guardrails
from chiller_forecast.domain.evaluation import Metrics, evaluate
from chiller_forecast.domain.gates import Gate, judge, passed

LIMITS: GateConfig = Guardrails.load().gates
INDEX = pd.date_range("2024-03-04", periods=24 * 14, freq="h")
TRUTH = pd.Series(np.where((INDEX.hour >= 9) & (INDEX.hour <= 22), 350.0, 50.0), index=INDEX)


def measure(noise: float, *, bias: float = 0.0, seed: int = 0, naive_noise: float = 40) -> Metrics:
    rng = np.random.default_rng(seed)
    predicted = TRUTH + bias + rng.normal(0, noise, len(TRUTH))
    naive = TRUTH + rng.normal(0, naive_noise, len(TRUTH))
    return evaluate(TRUTH, predicted.to_numpy(), naive)


def verdicts(
    challenger: Metrics, champion: Metrics | None, highest: float = 400
) -> dict[str, bool]:
    return {gate.id: gate.passed for gate in judge(challenger, champion, highest, LIMITS)}


def test_metrics_on_a_worked_example() -> None:
    index = pd.date_range("2024-03-04 08:00", periods=4, freq="h")
    actual = pd.Series([10.0, 20.0, 30.0, 40.0], index=index)
    naive = pd.Series([np.nan, 10.0, 10.0, 10.0], index=index)
    metrics = evaluate(actual, np.array([12.0, 18.0, 30.0, 44.0]), naive)
    assert metrics.rows == 4
    assert metrics.mae == pytest.approx(2.0)
    assert metrics.rmse == pytest.approx(np.sqrt(24 / 4))
    assert metrics.r2 == pytest.approx(1 - 24 / 500)
    assert metrics.bias == pytest.approx(-1.0)
    assert metrics.segments["working_hours"] == pytest.approx((2 + 0 + 4) / 3)
    assert metrics.segments["off_hours"] == pytest.approx(2.0)
    assert np.isnan(metrics.segments["weekend"])


@pytest.mark.proves("G2")
def test_model_and_naive_are_compared_on_the_same_hours() -> None:
    index = pd.date_range("2024-03-04", periods=4, freq="h")
    actual = pd.Series([10.0, 10.0, 10.0, 10.0], index=index)
    naive = pd.Series([np.nan, np.nan, 11.0, 11.0], index=index)
    metrics = evaluate(actual, np.array([10.0, 10.0, 12.0, 12.0]), naive)
    assert metrics.naive_mae == pytest.approx(1.0)
    assert metrics.mae_where_naive == pytest.approx(2.0)
    assert metrics.mae == pytest.approx(1.0)
    assert not verdicts(metrics, None)["G2"]


@pytest.mark.proves("G2")
def test_without_any_naive_forecast_there_is_no_proof_and_no_promotion() -> None:
    missing = pd.Series(np.nan, index=INDEX)
    assert not verdicts(evaluate(TRUTH, TRUTH.to_numpy(), missing), None)["G2"]


def test_a_good_first_model_passes_the_gates_that_need_no_champion() -> None:
    gates = judge(measure(5), None, 400, LIMITS)
    assert [gate.id for gate in gates] == ["G2", "G3", "G5", "G6"]
    assert passed(gates)


@pytest.mark.proves("G1")
def test_a_challenger_has_to_be_clearly_better_than_the_champion() -> None:
    champion = measure(5, seed=1)
    assert not verdicts(champion, champion)["G1"]
    assert not verdicts(measure(4.95, seed=1), champion)["G1"]
    assert verdicts(measure(4, seed=1), champion)["G1"]
    assert passed(judge(measure(2, seed=2), champion, 400, LIMITS))


@pytest.mark.proves("G2")
def test_a_model_no_better_than_last_week_is_rejected() -> None:
    assert verdicts(measure(10, naive_noise=40), None)["G2"]
    assert not verdicts(measure(35, naive_noise=40), None)["G2"]


@pytest.mark.proves("G3")
def test_a_model_that_explains_too_little_is_rejected() -> None:
    assert not verdicts(measure(90, naive_noise=400), None)["G3"]


@pytest.mark.proves("G4")
def test_winning_on_average_does_not_excuse_losing_a_segment() -> None:
    rng = np.random.default_rng(0)
    naive = TRUTH + rng.normal(0, 40, len(TRUTH))
    champion = evaluate(TRUTH, (TRUTH + rng.normal(0, 6, len(TRUTH))).to_numpy(), naive)
    off = np.asarray((INDEX.hour < 9) | (INDEX.hour > 22))
    predicted = TRUTH.to_numpy().copy()
    predicted[off] += rng.choice([-10.0, 10.0], off.sum())
    result = {
        gate.id: gate for gate in judge(evaluate(TRUTH, predicted, naive), champion, 400, LIMITS)
    }
    assert result["G1"].passed
    assert not result["G4"].passed
    assert "off_hours" in result["G4"].detail


@pytest.mark.proves("G5")
@pytest.mark.parametrize("bias", [-25, 25])
def test_a_biased_model_is_rejected(bias: float) -> None:
    assert not verdicts(measure(5, bias=bias), None)["G5"]


@pytest.mark.proves("G6")
def test_implausible_forecasts_are_rejected() -> None:
    assert not verdicts(measure(5), None, highest=200)["G6"]
    negative = evaluate(TRUTH, TRUTH.to_numpy() - 60, TRUTH + 100)
    assert not verdicts(negative, None)["G6"]


def test_metrics_that_cannot_be_computed_never_pass_a_gate() -> None:
    broken = evaluate(TRUTH, np.full(len(TRUTH), np.nan), TRUTH + 40)
    assert not any(verdicts(broken, measure(5)).values())


def test_no_gates_means_not_passed() -> None:
    assert not passed([])
    assert passed([Gate("G2", True, "")])


def test_segments_split_the_day_and_the_week_where_the_building_does() -> None:
    hours = pd.DatetimeIndex(
        [
            *("2024-03-08 08:00", "2024-03-08 09:00", "2024-03-08 22:00", "2024-03-08 23:00"),
            *("2024-03-09 09:00", "2024-03-10 09:00", "2024-03-11 08:00"),
        ]
    )
    actual = pd.Series(0.0, index=hours)
    one_wrong_hour = [evaluate(actual, np.eye(7)[n], actual).segments for n in range(7)]
    members = {
        name: [n for n, segments in enumerate(one_wrong_hour) if segments[name] > 0]
        for name in one_wrong_hour[0]
    }
    assert members == {
        "working_hours": [1, 2, 4, 5],
        "off_hours": [0, 3, 6],
        "weekday": [0, 1, 2, 3, 6],
        "weekend": [4, 5],
    }


def test_flat_metrics_name_every_segment() -> None:
    flat = measure(5).flat()
    assert {"mae", "r2", "bias", "mae_working_hours", "mae_off_hours", "mae_weekend"} <= set(flat)
    assert all(isinstance(value, int | float) for value in flat.values())


def exactly(**changes: float | dict[str, float]) -> Metrics:
    usual = {
        "rows": 336,
        "mae": 8.0,
        "rmse": 9.0,
        "r2": 0.95,
        "bias": 0.0,
        "naive_mae": 20.0,
        "mae_where_naive": 8.0,
        "lowest": 1.0,
        "highest": 300.0,
        "segments": {"weekday": 8.0, "weekend": 8.0},
    }
    return Metrics(**(usual | changes))


@pytest.mark.proves("G1", "G2", "G3", "G4", "G5", "G6")
@pytest.mark.parametrize(
    ("gate", "allowed", "refused"),
    [
        ("G1", {"mae": 8.0 * (1 - 0.02)}, {"mae": 7.85}),
        ("G2", {"mae_where_naive": 16.0}, {"mae_where_naive": 16.01}),
        ("G3", {"r2": 0.80}, {"r2": 0.799}),
        (
            "G4",
            {"segments": {"weekday": 1.0, "weekend": 8.0 * 1.1}},
            {"segments": {"weekday": 1.0, "weekend": 8.81}},
        ),
        ("G5", {"bias": -10.0}, {"bias": -10.01}),
        ("G5", {"bias": 10.0}, {"bias": 10.01}),
        ("G6", {"lowest": 0.0}, {"lowest": -0.01}),
        ("G6", {"highest": 360.0}, {"highest": 360.1}),
    ],
)
def test_a_model_exactly_at_a_limit_passes_and_one_beyond_it_does_not(
    gate: str, allowed: dict, refused: dict
) -> None:
    assert verdicts(exactly(**allowed), exactly(), highest=300)[gate]
    assert not verdicts(exactly(**refused), exactly(), highest=300)[gate]
