import json
import re
from collections import Counter
from itertools import pairwise

import pytest

from firmware.tests.simulation import Report, Simulator, rows_of

CONTRACT_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00")


def logged_lines(report: Report) -> list[str]:
    return [line for content in report.card.values() for line in content.splitlines()]


@pytest.mark.proves("ADR-0008")
def test_readings_after_a_reboot_never_replace_older_ones(simulator: Simulator) -> None:
    report = simulator.run("advance 5m\nreboot power_on\nadvance 5m")
    assert len(report.uploads) >= 8
    assert [upload["key"] for upload in report.uploads if upload["overwrote"]] == []


def test_nothing_on_the_card_disappears_after_a_reboot(simulator: Simulator) -> None:
    report = simulator.run("advance 5m\nreboot power_on\nadvance 5m")
    assert report.card_versions
    for path, versions in report.card_versions.items():
        for before, after in pairwise(versions):
            assert after.startswith(before), path


@pytest.mark.proves("ADR-0008")
@pytest.mark.parametrize(
    "outage",
    ["wifi all down", "server refuses_password", "rtc missing", "screen missing"],
)
def test_readings_reach_the_card_when_something_else_is_missing(
    simulator: Simulator, outage: str
) -> None:
    report = simulator.run(f"{outage}\nadvance 10m")
    assert sum("240.1" in line for line in logged_lines(report)) >= 9


def test_sampling_does_not_drift_over_a_day(simulator: Simulator) -> None:
    report = simulator.run("advance 1d")
    seconds = {upload["at"] % 60 for upload in report.uploads}
    minutes = {upload["at"] // 60 for upload in report.uploads}
    assert len(minutes) == 24 * 60
    assert max(seconds) - min(seconds) <= 5


def test_a_silent_meter_is_never_sent_as_text(simulator: Simulator) -> None:
    report = simulator.run("meter 2 silent\nadvance 5m")
    values = [value for upload in report.database.values() for value in upload.values()]
    assert values
    assert "nan" not in values
    assert not any("nan" in line for line in logged_lines(report))


@pytest.mark.parametrize("device", ["three_phase", "single_phase"])
def test_each_card_column_holds_what_its_name_says(simulator: Simulator, device: str) -> None:
    report = simulator.run(f"device {device}\nadvance 5m")
    lines = next(iter(report.card.values())).splitlines()
    header = next(index for index, line in enumerate(lines) if "oltage" in line)
    row = {name.lower(): value for name, value in rows_of("\n".join(lines[header:]))[-1].items()}
    volts = next(value for name, value in row.items() if name.startswith("voltage"))
    amps = next(value for name, value in row.items() if name.startswith("current"))
    assert (float(volts), float(amps)) == pytest.approx((240.1, 412.345), abs=0.01)


@pytest.mark.parametrize("device", ["three_phase", "single_phase"])
def test_both_devices_write_the_same_time_format(simulator: Simulator, device: str) -> None:
    report = simulator.run(f"device {device}\nadvance 5m")
    times = [json.loads(upload["value"])["timestamp"] for upload in report.uploads]
    assert times
    assert Counter(bool(CONTRACT_TIME.fullmatch(time)) for time in times) == {True: len(times)}
