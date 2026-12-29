from itertools import pairwise

import pytest

from firmware.tests.simulation import Simulator


def test_a_reading_is_taken_at_the_start_of_every_minute(simulator: Simulator) -> None:
    report = simulator.run("start 1798696739\nadvance 1h")
    epochs = [int(row["epoch"]) for row in report.readings]
    assert epochs == list(range(1_798_696_740, 1_798_696_740 + 3600, 60))


@pytest.mark.parametrize("trouble", ["server silent", "internet down", "server delays 30s"])
def test_a_slow_network_never_delays_a_reading(simulator: Simulator, trouble: str) -> None:
    report = simulator.run(f"{trouble}\nadvance 2h")
    epochs = [int(row["epoch"]) for row in report.readings]
    assert len(epochs) == 120
    assert {after - before for before, after in pairwise(epochs)} == {60}


def test_a_restart_never_gives_a_minute_a_second_reading(simulator: Simulator) -> None:
    report = simulator.run("advance 95s\nreboot power_on\nadvance 10s\nreboot power_on\nadvance 3m")
    minutes = [int(row["epoch"]) // 60 for row in report.readings]
    assert len(minutes) == len(set(minutes)) == 5


def test_minutes_without_power_are_not_made_up(simulator: Simulator) -> None:
    report = simulator.run("advance 5m\npower_cut 1h\nadvance 65m")
    epochs = [int(row["epoch"]) for row in report.readings]
    gaps = [after - before for before, after in pairwise(epochs)]
    assert len(epochs) == 10
    assert sorted(gaps)[-2:] == [60, 3660]


def test_a_silent_meter_leaves_its_columns_and_fields_out(simulator: Simulator) -> None:
    report = simulator.run("meter 2 silent\nadvance 2m")
    row = report.readings[0]
    uploaded = report.database[row["epoch"]]
    assert (row["voltage2"], row["current2"], row["power2"]) == ("", "", "")
    assert {name[-1] for name in uploaded if name != "timestamp"} == {"1", "3"}
