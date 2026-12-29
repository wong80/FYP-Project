import json
from pathlib import Path

import pandas as pd
import pytest

from chiller_forecast.config import Guardrails
from chiller_forecast.domain.columns import ENERGY, READING_COLUMNS, TARGET
from chiller_forecast.domain.esp32 import hourly_readings, read_samples
from chiller_forecast.domain.validation import History, validate

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "samples"
GUARDRAILS = Guardrails.load()
CONFIG = GUARDRAILS.firebase


def minutes(start: str = "2026-03-02 09:00", count: int = 150, legacy: bool = False) -> list[dict]:
    samples = []
    for at in pd.date_range(start, periods=count, freq="min"):
        old = f"{at.day}/{at.month}/{at.year} {at.hour}:{at.minute}:{at.second}"
        sample: dict = {"timestamp": old if legacy else f"{at.isoformat()}+08:00"}
        for phase, watts in enumerate((30_000.0, 31_000.0, 29_000.0), start=1):
            values = {"voltage": 240.0, "current": round(watts / 240 / 0.9, 3), "power": watts}
            for name, value in values.items():
                sample[f"{name}{phase}"] = str(value) if legacy else value
        samples.append(sample)
    return samples


def hourly(samples: list[dict], now: str) -> pd.DataFrame:
    return hourly_readings(read_samples(samples), CONFIG, pd.Timestamp(now))


@pytest.mark.parametrize("legacy", [False, True])
def test_minutes_become_hourly_means_in_kilowatts(legacy: bool) -> None:
    result = hourly(minutes(legacy=legacy), now="2026-03-02 11:40")
    assert list(result.index) == [
        pd.Timestamp("2026-03-02 09:00"),
        pd.Timestamp("2026-03-02 10:00"),
    ]
    assert list(result.columns) == list(READING_COLUMNS)
    assert result["activePowerA"].iloc[0] == pytest.approx(30.0)
    assert result[TARGET].iloc[0] == pytest.approx(90.0)
    assert result[ENERGY].isna().all()
    verdict = validate(
        result,
        history=History.of(),
        now=pd.Timestamp("2026-03-02 11:40"),
        config=GUARDRAILS.validation,
    )
    assert len(verdict.clean) == 2


def test_the_hour_that_is_still_running_is_left_out() -> None:
    assert hourly(minutes(count=59), now="2026-03-02 09:59").empty
    assert len(hourly(minutes(count=60), now="2026-03-02 10:00")) == 1


def test_an_outage_does_not_freeze_the_first_part_of_an_hour() -> None:
    samples = minutes(count=65)
    for sample in samples[35:60]:
        sample.update(power1=0.0, power2=0.0, power3=0.0)
    assert hourly(samples[:35], now="2026-03-02 10:05").empty
    assert hourly(samples[:50], now="2026-03-02 11:05").empty
    whole = hourly(samples, now="2026-03-02 11:05")
    assert whole[TARGET].to_dict() == {pd.Timestamp("2026-03-02 09:00"): pytest.approx(52.5)}


def test_part_of_an_hour_counts_when_the_device_measured_no_more() -> None:
    samples = minutes(count=35) + minutes("2026-03-02 12:10", count=5)
    result = hourly(samples, now="2026-03-02 12:20")
    assert list(result.index) == [pd.Timestamp("2026-03-02 09:00")]


def test_a_sample_from_the_future_says_nothing_about_earlier_hours() -> None:
    samples = minutes(count=35) + minutes("2027-01-01 00:00", count=1)
    assert hourly(samples, now="2026-03-02 10:05").empty


def test_an_hour_with_too_few_complete_samples_is_a_gap() -> None:
    samples = minutes(count=60 + 29)
    assert list(hourly(samples, now="2026-03-03").index) == [pd.Timestamp("2026-03-02 09:00")]
    silent = [
        {key: value for key, value in sample.items() if not key.endswith("2")} for sample in samples
    ]
    assert hourly(silent, now="2026-03-03").empty


def test_unreadable_values_and_times_are_ignored() -> None:
    samples = minutes(count=60, legacy=True)
    samples[0]["power1"] = "nan"
    samples[1]["timestamp"] = "garbage"
    del samples[2]["timestamp"]
    result = hourly(samples, now="2026-03-03")
    assert result["activePowerA"].iloc[0] == pytest.approx(30.0)


def test_a_sample_that_arrives_twice_counts_once() -> None:
    samples, later = minutes(count=30), minutes("2026-03-02 10:00", count=1)
    assert len(hourly(samples + later, now="2026-03-03")) == 1
    assert hourly(samples[:29] + samples[:29] + later, now="2026-03-03").empty


def test_no_samples_give_an_empty_table_with_the_right_columns() -> None:
    for nothing in ([], [None], [{}]):
        result = hourly(nothing, now="2026-03-03")
        assert result.empty
        assert list(result.columns) == list(READING_COLUMNS)


@pytest.mark.parametrize(
    ("name", "complete"),
    [("three-phase", 2), ("meter-2-silent", 0), ("single-phase", 0), ("legacy-three-phase", 1)],
)
def test_every_contract_sample_is_understood(name: str, complete: int) -> None:
    payload = json.loads((CONTRACTS / f"{name}.json").read_text(encoding="utf-8"))
    records = list(payload.values()) if isinstance(payload, dict) else payload
    samples = read_samples(records)
    assert len(samples) == len(records)
    assert int(samples.notna().all(axis=1).sum()) == complete


def test_contract_sample_times_are_malaysian_local_time() -> None:
    new = json.loads((CONTRACTS / "three-phase.json").read_text(encoding="utf-8"))
    old = json.loads((CONTRACTS / "legacy-three-phase.json").read_text(encoding="utf-8"))
    assert read_samples(new.values()).index[0] == pd.Timestamp("2026-12-31 14:00")
    assert read_samples(old).index[0] == pd.Timestamp("2025-02-01 09:05:03")


def test_a_sample_at_the_start_of_the_running_hour_is_not_an_hour_yet() -> None:
    config = CONFIG.model_copy(update={"min_samples_per_hour": 1})
    result = hourly_readings(
        read_samples(minutes(count=61)), config, pd.Timestamp("2026-03-02 10:00")
    )
    assert list(result.index) == [pd.Timestamp("2026-03-02 09:00")]
