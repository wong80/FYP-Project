from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from chiller_forecast.domain.columns import TARGET
from chiller_forecast.domain.features import (
    LOOKBACK_HOURS,
    NOTEBOOK_FEATURES,
    build_features,
    feature_names,
    features_at,
    hide_lags,
    observed,
)
from service.tests.support import make_readings

HOUR = pd.Timedelta(hours=1)


def notebook_features(readings: pd.DataFrame) -> pd.DataFrame:
    df = readings.copy()
    df["hour"] = df.index.hour
    df["dayofweek"] = df.index.day_of_week
    df["quarter"] = df.index.quarter
    df["month"] = df.index.month
    df["dayofyear"] = df.index.day_of_year
    df["dayofmonth"] = df.index.day
    df["weekofyear"] = df.index.isocalendar().week.astype(int)
    df["hour_sin"] = np.sin(2 * np.pi * df["hour"] / 24)
    df["hour_cos"] = np.cos(2 * np.pi * df["hour"] / 24)
    df["dow_sin"] = np.sin(2 * np.pi * df["dayofweek"] / 7)
    df["dow_cos"] = np.cos(2 * np.pi * df["dayofweek"] / 7)
    df["month_sin"] = np.sin(2 * np.pi * df["month"] / 12)
    df["month_cos"] = np.cos(2 * np.pi * df["month"] / 12)
    df["is_weekend"] = (df["dayofweek"] >= 5).astype(int)
    df["is_working_hours"] = ((df["hour"] >= 9) & (df["hour"] <= 22)).astype(int)
    target = df["activePowerT"].to_dict()
    for name, days in {"24h": 1, "7d": 7, "8d": 8, "9d": 9, "10d": 10, "14d": 14}.items():
        df[f"lag_{name}"] = (df.index - pd.Timedelta(days=days)).map(target)
    power, current = df["activePowerA"].to_dict(), df["currentA"].to_dict()
    for number, days in {1: 7, 2: 14}.items():
        df[f"activePowerA_lag{number}"] = (df.index - pd.Timedelta(days=days)).map(power)
        df[f"currentA_lag{number}"] = (df.index - pd.Timedelta(days=days)).map(current)
    previous = df["activePowerT"].shift(1)
    df["rolling_mean_24h"] = previous.rolling(window=24, min_periods=1).mean()
    df["rolling_std_24h"] = previous.rolling(window=24, min_periods=1).std()
    df["rolling_mean_7d"] = previous.rolling(window=168, min_periods=1).mean()
    df["rolling_std_7d"] = previous.rolling(window=168, min_periods=1).std()
    df["diff_24h"] = df["lag_24h"] - df["lag_7d"]
    return df


@pytest.mark.proves("T2")
def test_features_equal_the_research_notebook_on_gapless_data(readings: pd.DataFrame) -> None:
    names = list(NOTEBOOK_FEATURES)
    pd.testing.assert_frame_equal(
        build_features(readings)[names], notebook_features(readings)[names], check_dtype=False
    )


@pytest.mark.proves("T2")
def test_features_equal_the_notebook_on_building_data_away_from_the_gap(
    building_data: pd.DataFrame,
) -> None:
    names = list(NOTEBOOK_FEATURES)
    steps = building_data.index.to_series().diff()
    after_gap = steps[steps > HOUR].index.max() + LOOKBACK_HOURS * HOUR
    comparable = building_data.index >= after_gap
    assert comparable.sum() > 1000
    ours = build_features(building_data).reindex(building_data.index)
    pd.testing.assert_frame_equal(
        ours.loc[comparable, names],
        notebook_features(building_data).loc[comparable, names],
        check_dtype=False,
    )


def test_feature_names_say_how_old_each_reading_is() -> None:
    assert len(NOTEBOOK_FEATURES) == 30
    assert feature_names() == [*NOTEBOOK_FEATURES, "lag_1h", "lag_2h", "lag_3h"]
    assert feature_names(2)[-3:] == ["lag_3h", "lag_4h", "lag_5h"]
    assert len(set(feature_names(5))) == 33


@pytest.mark.parametrize("delay", [0, 1, 2])
def test_recent_lags_are_real_hours_ago(readings: pd.DataFrame, delay: int) -> None:
    features = build_features(readings, delay)
    at = readings.index[100]
    for name in feature_names(delay)[-3:]:
        hours = int(name.removeprefix("lag_").removesuffix("h"))
        assert features.loc[at, name] == readings.loc[at - hours * HOUR, TARGET]


@pytest.mark.proves("T3")
@settings(max_examples=40, deadline=None)
@given(position=st.integers(30, 24 * 21 - 1), delay=st.integers(0, 6), factor=st.floats(2, 9))
def test_features_never_use_readings_that_are_not_available_yet(
    position: int, delay: int, factor: float
) -> None:
    readings = make_readings()
    at = readings.index[position]
    changed = readings.copy()
    unavailable = changed.index >= at - delay * HOUR
    changed.loc[unavailable, ["activePowerT", "activePowerA", "currentA"]] *= factor
    names = feature_names(delay)
    before = build_features(readings, delay).loc[at, names]
    after = build_features(changed, delay).loc[at, names]
    pd.testing.assert_series_equal(before, after)


@pytest.mark.proves("D9")
def test_a_gap_is_never_bridged_or_filled(readings: pd.DataFrame) -> None:
    missing = readings.index[400:404]
    features = build_features(readings.drop(missing))
    assert len(features) == len(readings)
    assert features.loc[missing, TARGET].isna().all()
    inside, after = readings.index[410], readings.index[430]
    assert np.isnan(features.loc[missing[-1] + HOUR, "lag_1h"])
    assert features.loc[after, "lag_24h"] == readings.loc[after - 24 * HOUR, TARGET]
    window = readings.drop(missing).loc[inside - 24 * HOUR : inside - HOUR, TARGET]
    assert len(window) == 20
    assert features.loc[inside, "rolling_mean_24h"] == pytest.approx(window.mean())


@pytest.mark.proves("D9")
def test_only_observed_hours_are_training_rows(readings: pd.DataFrame) -> None:
    rows = observed(build_features(readings.drop(readings.index[10:13])))
    assert len(rows) == len(readings) - 3
    assert rows[TARGET].notna().all()


@pytest.mark.proves("T2")
@pytest.mark.parametrize("delay", [0, 1, 2])
def test_scoring_rows_equal_training_rows(readings: pd.DataFrame, delay: int) -> None:
    training = build_features(readings, delay)
    for at in readings.index[[LOOKBACK_HOURS + 9, -1]]:
        known = readings[readings.index <= at - (1 + delay) * HOUR]
        row = features_at(known, pd.DatetimeIndex([at]), delay)
        assert list(row.columns) == feature_names(delay)
        pd.testing.assert_series_equal(
            row.loc[at], training.loc[at, feature_names(delay)], check_names=False
        )


def test_features_for_an_hour_after_the_last_reading(readings: pd.DataFrame) -> None:
    at = readings.index[-1] + HOUR
    row = features_at(readings, pd.DatetimeIndex([at]))
    assert row.loc[at, "lag_1h"] == readings[TARGET].iloc[-1]
    assert row.loc[at, "lag_7d"] == readings.loc[at - 168 * HOUR, TARGET]


@pytest.mark.proves("T2")
@pytest.mark.parametrize("delay", [0, 2])
def test_scoring_needs_no_more_history_than_the_declared_lookback(delay: int) -> None:
    readings = make_readings(24 * 40, weather_kw=60)
    for at in readings.index[-24:]:
        recent = readings[readings.index >= at - LOOKBACK_HOURS * HOUR]
        everything, enough = (
            features_at(part, pd.DatetimeIndex([at]), delay) for part in (readings, recent)
        )
        pd.testing.assert_frame_equal(enough, everything, check_exact=True)


@pytest.mark.proves("T7")
@pytest.mark.proves("ADR-0013")
def test_a_computer_with_another_mathematics_library_gets_the_same_inputs(
    readings: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    def off_by_one_bit(function: Callable[[np.ndarray], np.ndarray]) -> Callable[..., np.ndarray]:
        return lambda angle: np.nextafter(function(angle), np.inf)

    here = build_features(readings)
    for name in ("sin", "cos"):
        monkeypatch.setattr(np, name, off_by_one_bit(getattr(np, name)))
    pd.testing.assert_frame_equal(build_features(readings), here, check_exact=True)


@pytest.mark.proves("ADR-0013")
def test_calculated_inputs_carry_no_random_last_digits(readings: pd.DataFrame) -> None:
    calculated = build_features(readings).filter(regex="_sin$|_cos$|^rolling_|^diff_")
    assert len(calculated.columns) == 11
    pd.testing.assert_frame_equal(calculated, calculated.round(6), check_exact=True)


def test_hiding_lags_is_repeatable_and_spares_what_must_stay(readings: pd.DataFrame) -> None:
    features = build_features(readings, 1)[feature_names(1)]
    hidden = hide_lags(features, delay_hours=1, share=0.1, seed=7)
    again = hide_lags(features, delay_hours=1, share=0.1, seed=7)
    pd.testing.assert_frame_equal(hidden, again)
    changed = hidden.isna() & features.notna()
    touched = set(changed.columns[changed.any()])
    assert {"lag_3h", "lag_4h", "lag_24h", "lag_7d", "currentA_lag2"} <= touched
    assert not touched & {"hour", "is_weekend", "rolling_mean_24h", "diff_24h", "lag_2h"}
    assert changed["lag_24h"].mean() == pytest.approx(0.1, abs=0.04)
    untouched = hide_lags(features, delay_hours=1, share=0.0, seed=7)
    pd.testing.assert_frame_equal(untouched, features.astype(float))


@pytest.mark.parametrize(
    ("spoil", "error", "message"),
    [
        (lambda frame: frame.iloc[::-1], ValueError, "sorted"),
        (lambda frame: pd.concat([frame, frame.iloc[:1]]), ValueError, "unique"),
        (lambda frame: frame.set_axis(frame.index + HOUR / 3), ValueError, "whole hours"),
        (lambda frame: frame.reset_index(drop=True), TypeError, "time"),
        (lambda frame: frame.drop(columns=["currentA"]), KeyError, "lack the columns"),
    ],
)
def test_malformed_readings_are_refused(
    readings: pd.DataFrame,
    spoil: Callable[[pd.DataFrame], pd.DataFrame],
    error: type[Exception],
    message: str,
) -> None:
    with pytest.raises(error, match=message):
        build_features(spoil(readings))
