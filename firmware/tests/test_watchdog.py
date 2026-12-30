import pytest

from firmware.tests.simulation import Simulator


@pytest.mark.proves("ADR-0009")
def test_a_stalled_loop_restarts_the_device_and_loses_nothing(simulator: Simulator) -> None:
    report = simulator.run("advance 5m\nmeter 1 hangs 10m\nadvance 10m")
    assert [boot["reason"] for boot in report.of("boot")] == ["power_on", "task_watchdog"]
    assert [event["detail"] for event in report.events if event["event"] == "boot"] == [
        "power_on",
        "task_watchdog",
    ]
    assert len(report.readings) >= 12
    assert list(report.database) == [row["epoch"] for row in report.readings]


@pytest.mark.parametrize(
    "trouble",
    [
        "server silent",
        "internet down",
        "wifi all down",
        "card missing",
        "rtc missing\nmeter 1 silent\nmeter 2 silent\nmeter 3 silent\ncard missing\nserver silent",
    ],
)
def test_ordinary_trouble_never_triggers_the_watchdog(simulator: Simulator, trouble: str) -> None:
    report = simulator.run(f"{trouble}\nadvance 3h")
    assert len(report.of("boot")) == 1
