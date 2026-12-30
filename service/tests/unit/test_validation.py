import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from chiller_forecast.config import Guardrails, ValidationConfig
from chiller_forecast.domain.columns import (
    ENERGY,
    INDEX,
    PHASE_CURRENTS,
    PHASE_POWERS,
    PHASE_VOLTAGES,
    REQUIRED,
    TARGET,
)
from chiller_forecast.domain.validation import (
    BatchRejectedError,
    History,
    Verdict,
    completeness,
    find_gaps,
    unseen,
    validate,
)
from service.tests.support import make_readings, with_power

CONFIG = Guardrails.load().validation
NOW = pd.Timestamp("2030-01-01")
HOUR = pd.Timedelta(hours=1)


def check(
    batch: pd.DataFrame,
    *,
    before: pd.DataFrame | None = None,
    rejected: pd.DataFrame | None = None,
    now: pd.Timestamp = NOW,
    config: ValidationConfig = CONFIG,
) -> Verdict:
    history = History.of(accepted=before, rejected=rejected)
    return validate(batch, history=history, now=now, config=config)


def reasons(verdict: Verdict) -> dict[pd.Timestamp, set[str]]:
    return {at: set(text.split(";")) for at, text in verdict.quarantine["reason"].items()}


def hour_by_hour(frame: pd.DataFrame, split: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    accepted, rejected = frame.iloc[:split], frame.iloc[:0]
    for position in range(split, len(frame)):
        verdict = check(frame.iloc[[position]], before=accepted, rejected=rejected)
        accepted = pd.concat([accepted, verdict.clean])
        rejected = pd.concat([rejected, verdict.quarantine.drop(columns="reason")])
    return accepted.iloc[split:], rejected


def test_good_readings_pass(readings: pd.DataFrame) -> None:
    verdict = check(readings)
    pd.testing.assert_frame_equal(verdict.clean, readings)
    assert verdict.quarantine.empty
    assert verdict.gaps.empty


@pytest.mark.proves("D1")
def test_a_batch_with_a_missing_column_is_rejected(readings: pd.DataFrame) -> None:
    with pytest.raises(BatchRejectedError, match="voltageB"):
        check(readings.drop(columns=["voltageB"]))


@pytest.mark.proves("D1")
def test_a_batch_with_text_in_a_number_column_is_rejected(readings: pd.DataFrame) -> None:
    broken = readings.astype(object)
    broken.iloc[3, broken.columns.get_loc("currentB")] = "n/a"
    with pytest.raises(BatchRejectedError, match="currentB"):
        check(broken)


@pytest.mark.proves("D1")
def test_a_batch_without_local_naive_timestamps_is_rejected(readings: pd.DataFrame) -> None:
    with pytest.raises(BatchRejectedError, match="time zone"):
        check(readings.tz_localize("UTC"))
    with pytest.raises(BatchRejectedError, match="timestamps"):
        check(readings.reset_index(drop=True))


@pytest.mark.proves("D1")
def test_unknown_columns_are_dropped_and_order_restored(readings: pd.DataFrame) -> None:
    shuffled = readings.assign(extra=1.0).iloc[::-1]
    pd.testing.assert_frame_equal(check(shuffled).clean, readings)


@pytest.mark.parametrize("stored", [0, 100])
def test_an_empty_batch_is_fine(readings: pd.DataFrame, stored: int) -> None:
    verdict = check(readings.iloc[:0], before=readings.iloc[:stored])
    assert verdict.clean.empty
    assert verdict.quarantine.empty


@pytest.mark.proves("D1")
def test_a_batch_with_rows_without_a_time_is_rejected(readings: pd.DataFrame) -> None:
    times = readings.index.to_series()
    times.iloc[3:5] = pd.NaT
    with pytest.raises(BatchRejectedError, match="2 row"):
        check(readings.set_axis(pd.DatetimeIndex(times)))


@pytest.mark.parametrize("unit", ["s", "ms", "us", "ns"])
def test_only_unknown_rows_are_judged_again(readings: pd.DataFrame, unit: str) -> None:
    batch = readings.iloc[:10].set_axis(readings.index[:10].as_unit(unit))
    accepted, rejected = readings.iloc[:4], readings.iloc[4:8].assign(reason="stuck_sensor")
    rejected.iloc[0, rejected.columns.get_loc("voltageA")] += 1
    fresh = unseen(batch, History(accepted, rejected))
    assert list(fresh.index) == list(readings.index[[4, 8, 9]])


@pytest.mark.proves("D2")
def test_future_and_unaligned_timestamps_are_quarantined(readings: pd.DataFrame) -> None:
    now = pd.Timestamp("2024-03-10 12:00")
    unaligned = readings.index[5] + pd.Timedelta(minutes=17)
    frame = readings.set_axis(readings.index.where(readings.index != readings.index[5], unaligned))
    found = reasons(check(frame.rename_axis(INDEX), now=now))
    assert found[unaligned] == {"not_hour_aligned"}
    late = [at for at, why in found.items() if "future_timestamp" in why]
    assert min(late) == now + HOUR
    assert len(late) == (frame.index > now).sum()


@pytest.mark.proves("D2")
@pytest.mark.parametrize(
    ("at", "now", "reason"),
    [
        ("2024-03-04 10:00", "2024-03-04 09:55", None),
        ("2024-03-04 10:00", "2024-03-04 09:54", "future_timestamp"),
        ("2023-01-01 00:00", "2024-03-04 09:54", None),
        ("2022-12-31 23:00", "2024-03-04 09:54", "implausibly_old_timestamp"),
    ],
)
def test_the_accepted_period_has_exact_borders(at: str, now: str, reason: str | None) -> None:
    verdict = check(make_readings(hours=1, start=at), now=pd.Timestamp(now))
    assert list(verdict.quarantine["reason"]) == ([] if reason is None else [reason])


@pytest.mark.proves("D2")
def test_a_clock_that_fell_back_to_its_factory_date_is_caught(readings: pd.DataFrame) -> None:
    factory = pd.Timestamp("2000-01-01")
    frame = readings.rename(index={readings.index[0]: factory}).rename_axis(INDEX)
    assert reasons(check(frame))[factory] == {"implausibly_old_timestamp"}


@pytest.mark.proves("D2")
def test_repeated_rows_collapse_and_contradicting_rows_are_quarantined(
    readings: pd.DataFrame,
) -> None:
    same = readings.iloc[[10]]
    different = readings.iloc[[20]].assign(voltageA=lambda frame: frame.voltageA + 1)
    verdict = check(pd.concat([readings, same, different]))
    assert readings.index[10] in verdict.clean.index
    assert readings.index[20] not in verdict.clean.index
    contradiction = verdict.quarantine.loc[[readings.index[20]]]
    assert list(contradiction["reason"]) == ["conflicting_duplicate"] * 2


@pytest.mark.parametrize(
    ("column", "value", "reason"),
    [
        ("voltageA", 150.0, "phase_voltage_out_of_range"),
        ("voltageA", 199.9, "phase_voltage_out_of_range"),
        ("voltageL12", 600.0, "line_voltage_out_of_range"),
        ("currentB", -1.0, "current_out_of_range"),
        ("currentC", 5000.0, "current_out_of_range"),
        ("voltageC", np.nan, "missing_value"),
        ("voltageA", np.inf, "missing_value"),
        ("voltageB", -np.inf, "missing_value"),
        ("activePowerB", np.nan, "missing_value"),
    ],
)
@pytest.mark.proves("D3")
def test_values_outside_physical_limits_are_quarantined(
    readings: pd.DataFrame, column: str, value: float, reason: str
) -> None:
    at = readings.index[30]
    readings.loc[at, column] = value
    assert reason in reasons(check(readings))[at]


@pytest.mark.proves("D3", "D4", "D5")
@pytest.mark.parametrize(
    ("allowed", "refused", "reason"),
    [
        ({"voltageA": 200.0}, {"voltageA": 199.9}, "phase_voltage_out_of_range"),
        ({"voltageB": 270.0}, {"voltageB": 270.1}, "phase_voltage_out_of_range"),
        ({"voltageL12": 350.0}, {"voltageL12": 349.9}, "line_voltage_out_of_range"),
        ({"voltageL31": 470.0}, {"voltageL31": 470.1}, "line_voltage_out_of_range"),
        ({"currentC": 2000.0}, {"currentC": 2000.1}, "current_out_of_range"),
        ({TARGET: 152.0}, {TARGET: 152.1}, "phase_sum_mismatch"),
        (
            {"activePowerA": 105.0, TARGET: 205.0},
            {"activePowerA": 105.1, TARGET: 205.1},
            "power_exceeds_apparent",
        ),
    ],
)
def test_a_value_at_the_limit_passes_and_one_beyond_it_does_not(
    allowed: dict[str, float], refused: dict[str, float], reason: str
) -> None:
    usual = dict.fromkeys(PHASE_VOLTAGES, 250.0) | dict.fromkeys(PHASE_CURRENTS, 400.0)
    usual |= dict.fromkeys(PHASE_POWERS, 50.0) | {TARGET: 150.0}
    frame = make_readings(hours=1).assign(**usual)
    assert check(frame.assign(**allowed)).quarantine.empty
    assert list(check(frame.assign(**refused)).quarantine["reason"]) == [reason]


@pytest.mark.proves("D3")
def test_total_power_has_limits_and_the_limits_themselves_pass(readings: pd.DataFrame) -> None:
    high, limit = readings.index[30], readings.index[60]
    frame = with_power(with_power(readings, pd.Index([high]), 1000.3), pd.Index([limit]), 1000.0)
    found = reasons(check(frame))
    assert "power_out_of_range" in found[high]
    assert limit not in found


def test_columns_a_source_does_not_measure_may_be_empty(readings: pd.DataFrame) -> None:
    unmeasured = [ENERGY, "voltageL12", "voltageL23", "voltageL31"]
    readings[unmeasured] = np.nan
    assert len(check(readings).clean) == len(readings)


@pytest.mark.proves("D4")
def test_total_must_equal_the_sum_of_phases(readings: pd.DataFrame) -> None:
    wrong, tolerated = readings.index[40], readings.index[41]
    readings.loc[wrong, TARGET] += CONFIG.phase_sum_tolerance_kw + 0.1
    readings.loc[tolerated, TARGET] += CONFIG.phase_sum_tolerance_kw - 0.1
    assert reasons(check(readings)) == {wrong: {"phase_sum_mismatch"}}


@pytest.mark.proves("D5")
@pytest.mark.parametrize("phase", ["A", "B", "C"])
def test_real_power_cannot_exceed_apparent_power(readings: pd.DataFrame, phase: str) -> None:
    at = readings.index[50]
    apparent = readings.loc[at, f"activePower{phase}"] * 1000 / readings.loc[at, f"voltage{phase}"]
    readings.loc[at, f"current{phase}"] = apparent * 0.5
    assert reasons(check(readings)) == {at: {"power_exceeds_apparent"}}


@pytest.mark.proves("D6")
def test_the_energy_counter_may_not_run_backwards(readings: pd.DataFrame) -> None:
    before, batch = readings.iloc[:100], readings.iloc[100:].copy()
    batch.iloc[0, batch.columns.get_loc(ENERGY)] = before[ENERGY].iloc[-1] - 10
    verdict = check(batch, before=before)
    assert reasons(verdict) == {batch.index[0]: {"energy_counter_decreased"}}


@pytest.mark.proves("D6")
def test_a_replaced_energy_meter_costs_one_reading_not_all_later_ones(
    readings: pd.DataFrame,
) -> None:
    swapped = readings.iloc[:120].copy()
    swapped.iloc[100:, swapped.columns.get_loc(ENERGY)] -= 2_000_000
    at_once = check(swapped.iloc[100:], before=swapped.iloc[:100])
    accepted, rejected = hour_by_hour(swapped, 100)
    assert list(at_once.quarantine.index) == [swapped.index[100]]
    assert list(rejected.index) == [swapped.index[100]]
    pd.testing.assert_frame_equal(accepted, at_once.clean, check_freq=False)


@pytest.mark.proves("D6")
def test_the_energy_counter_may_stand_still_while_the_chiller_is_off(
    readings: pd.DataFrame,
) -> None:
    night = readings.index[100:112]
    frame = with_power(readings, night, 0.0)
    frame.loc[night, ENERGY] = frame[ENERGY].iloc[99]
    assert check(frame).quarantine.empty


@pytest.mark.proves("D6")
@pytest.mark.parametrize(("extra", "flagged"), [(106.0, False), (106.5, True), (-101.0, False)])
def test_the_energy_rate_tolerance_is_a_share_of_power_plus_a_constant(
    extra: float, flagged: bool
) -> None:
    frame = make_readings(hours=24)
    frame = with_power(with_power(frame, frame.index[::2], 100.0), frame.index[1::2], 102.0)
    rises = np.full(24, 101.0)
    rises[12] += extra
    verdict = check(frame.assign(**{ENERGY: 1e6 + rises.cumsum()}))
    assert list(verdict.flags.columns) == [INDEX, "check", "detail"]
    assert list(verdict.flags[INDEX]) == ([frame.index[12]] if flagged else [])
    if flagged:
        assert verdict.flags["detail"].iloc[0] == "counter rose 207.5 kWh, mean power 101.0 kW"


@pytest.mark.proves("D6")
def test_energy_that_does_not_match_power_is_flagged_not_blocked(readings: pd.DataFrame) -> None:
    readings.iloc[60:, readings.columns.get_loc(ENERGY)] += 5_000
    verdict = check(readings)
    assert verdict.quarantine.empty
    flagged = verdict.flags.loc[verdict.flags["check"] == "energy_rate_mismatch", INDEX]
    assert list(flagged) == [readings.index[60]]


@pytest.mark.proves("D7")
def test_a_stuck_sensor_is_quarantined_across_the_batch_border(readings: pd.DataFrame) -> None:
    frame = with_power(readings, readings.index[98:104], 123.456)
    verdict = check(frame.iloc[100:], before=frame.iloc[:100])
    assert list(verdict.quarantine.index) == list(frame.index[100:104])
    assert all(why == {"stuck_sensor"} for why in reasons(verdict).values())


@pytest.mark.proves("D7")
def test_five_equal_hours_are_not_stuck(readings: pd.DataFrame) -> None:
    assert check(with_power(readings, readings.index[10:15], 123.456)).quarantine.empty


@pytest.mark.proves("D7")
def test_a_sensor_that_stays_stuck_stays_quarantined_hour_by_hour(readings: pd.DataFrame) -> None:
    frame = with_power(readings, readings.index[100:130], 123.456).iloc[:140]
    accepted, rejected = hour_by_hour(frame, 100)
    unseen = CONFIG.stuck_run_hours - 1
    assert list(rejected.index) == list(frame.index[100 + unseen : 130])
    assert list(accepted.index[unseen:]) == list(frame.index[130:140])


@pytest.mark.proves("D7")
def test_an_unaligned_row_does_not_hide_a_stuck_sensor(readings: pd.DataFrame) -> None:
    frame = with_power(readings, readings.index[1:10], 123.456)
    first = frame.index[0] + pd.Timedelta(minutes=17)
    verdict = check(frame.rename(index={frame.index[0]: first}).rename_axis(INDEX))
    assert list(verdict.quarantine.index) == [first, *frame.index[1:10]]


@pytest.mark.proves("D7")
def test_a_chiller_that_is_switched_off_is_not_a_stuck_sensor(readings: pd.DataFrame) -> None:
    night = readings.index[100:112]
    verdict = check(with_power(readings, night, 0.0))
    assert verdict.quarantine.empty


@pytest.mark.proves("D8")
def test_a_spike_is_flagged_for_review_and_kept(readings: pd.DataFrame) -> None:
    at = readings.index[24 * 14 + 12]
    config = CONFIG.model_copy(update={"spike_min_samples": 2})
    verdict = check(with_power(readings, pd.Index([at]), 900.0), config=config)
    assert at in verdict.clean.index
    assert at in set(verdict.flags.loc[verdict.flags["check"] == "spike", INDEX])


def weekly(values: list[float], hour: int = 34) -> tuple[pd.DataFrame, pd.DatetimeIndex]:
    frame = make_readings(hours=168 * len(values))
    same_hour = frame.index[hour::168]
    for at, kilowatts in zip(same_hour, values, strict=True):
        frame = with_power(frame, pd.Index([at]), kilowatts)
    return frame, same_hour


def spikes(frame: pd.DataFrame, at: pd.Index) -> dict[pd.Timestamp, str]:
    flags = check(frame).flags
    chosen = flags[(flags["check"] == "spike") & flags[INDEX].isin(at)]
    return dict(zip(chosen[INDEX], chosen["detail"], strict=True))


@pytest.mark.proves("D8")
def test_a_spike_is_measured_against_the_same_hour_of_other_weeks() -> None:
    frame, same_hour = weekly([96.0, 98.0, 100.0, 102.0, 104.0, 200.0])
    assert spikes(frame, same_hour) == {same_hour[5]: "robust z 22.3 for this hour of the week"}


@pytest.mark.proves("D8")
def test_an_unusually_low_reading_is_a_spike_too() -> None:
    frame, same_hour = weekly([196.0, 198.0, 200.0, 202.0, 204.0, 100.0])
    assert list(spikes(frame, same_hour)) == [same_hour[5]]


@pytest.mark.proves("D8")
def test_a_very_regular_hour_has_small_spikes() -> None:
    frame, same_hour = weekly([99.8, 99.9, 100.0, 100.1, 100.2, 120.0])
    assert list(spikes(frame, same_hour)) == [same_hour[5]]


@pytest.mark.proves("D8")
def test_three_weeks_are_too_few_to_call_something_a_spike() -> None:
    values = [98.0, 100.0, 300.0]
    assert spikes(*weekly(values)) == {}
    assert len(spikes(*weekly([*values, 102.0]))) == 1


@pytest.mark.proves("D8")
def test_an_hour_that_is_usually_off_is_not_a_spike_when_on() -> None:
    assert spikes(*weekly([0.0, 0.0, 0.0, 0.0, 0.0, 200.0])) == {}


@pytest.mark.proves("D9")
def test_gaps_are_reported_and_not_filled(readings: pd.DataFrame) -> None:
    missing = readings.index[50:53]
    verdict = check(readings.drop(missing))
    assert len(verdict.clean) == len(readings) - 3
    assert verdict.gaps.to_dict("records") == [
        {"gap_start": missing[0], "gap_end": missing[-1], "missing_hours": 3}
    ]
    assert verdict.gap_hours == 3


@pytest.mark.proves("D9")
def test_a_gap_since_the_last_stored_reading_counts() -> None:
    frame = make_readings(hours=48)
    arrived = frame.index[15:]
    gaps = find_gaps(frame.index[:10].union(arrived), arrived)
    assert gaps["missing_hours"].tolist() == [5]


@pytest.mark.proves("D9")
def test_a_gap_is_reported_once_when_the_reading_after_it_arrives() -> None:
    index = make_readings(hours=48).index
    stored = index.drop(index[10:16])
    arrived = index[[13]]
    gaps = find_gaps(stored.union(arrived), arrived)
    assert gaps.to_dict("records") == [
        {"gap_start": index[10], "gap_end": index[12], "missing_hours": 3}
    ]


def test_late_readings_are_judged_among_the_stored_ones(readings: pd.DataFrame) -> None:
    frame = with_power(readings, readings.index[100:106], 123.456)
    late = frame.index[[50, 102]]
    batch = frame.loc[late].copy()
    batch.loc[late[0], ENERGY] = frame[ENERGY].iloc[49] - 1
    verdict = check(batch, before=frame.drop(late))
    assert reasons(verdict) == {late[0]: {"energy_counter_decreased"}, late[1]: {"stuck_sensor"}}


def test_a_corrected_reading_replaces_the_rejected_one(readings: pd.DataFrame) -> None:
    at = readings.index[[100]]
    wrong = readings.loc[at].assign(**{ENERGY: 9e9})
    verdict = check(readings.loc[at], before=readings.iloc[:100], rejected=wrong)
    assert verdict.quarantine.empty


@pytest.mark.proves("D10")
def test_completeness_is_the_share_of_hours_with_a_reading() -> None:
    start = pd.Timestamp("2024-01-01")
    index = pd.date_range(start, periods=90, freq="h")
    assert completeness(index, start, start + 100 * HOUR) == pytest.approx(0.9)
    assert completeness(index, start + 80 * HOUR, start + 100 * HOUR) == pytest.approx(0.5)
    assert completeness(index, start, start) == 0.0


def test_building_data_loses_only_physically_impossible_rows(building_data: pd.DataFrame) -> None:
    verdict = check(building_data)
    counts = verdict.quarantine["reason"].value_counts().to_dict()
    assert counts == {"phase_sum_mismatch": 7, "power_exceeds_apparent": 6}
    assert verdict.gap_hours == 16


def test_checking_the_newest_days_alone_equals_checking_everything(
    building_data: pd.DataFrame,
) -> None:
    everything = check(building_data)
    newest = check(building_data.iloc[-72:], before=building_data.iloc[:-72])
    pd.testing.assert_frame_equal(newest.clean, everything.clean.loc[newest.clean.index.min() :])


@settings(max_examples=60, deadline=None)
@given(
    data=st.data(),
    column=st.sampled_from(["voltageA", "currentB", "activePowerC", "activePowerT", ENERGY]),
    value=st.one_of(st.just(float("nan")), st.floats(-1e7, 1e7), st.just(float("inf"))),
)
def test_every_row_ends_up_in_exactly_one_place(
    data: st.DataObject, column: str, value: float
) -> None:
    frame = make_readings(hours=72)
    at = frame.index[data.draw(st.integers(0, len(frame) - 1))]
    frame.loc[at, column] = value
    verdict = check(frame)
    assert not set(verdict.clean.index) & set(verdict.quarantine.index)
    assert set(verdict.clean.index) | set(verdict.quarantine.index) == set(frame.index)
    assert np.isfinite(verdict.clean[list(REQUIRED)].to_numpy(dtype=float)).all()
