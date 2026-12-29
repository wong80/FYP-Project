import pytest

from firmware.tests.simulation import Simulator

UNTRUSTED = ["rtc lost_power", "rtc missing", "rtc garbled"]


def test_offline_readings_use_the_rtc(simulator: Simulator) -> None:
    report = simulator.run("wifi all down\nadvance 3m")
    assert report.readings[0]["timestamp"] == "2026-12-31T14:00:00+08:00"


@pytest.mark.proves("ADR-0008")
@pytest.mark.parametrize("fault", UNTRUSTED)
def test_without_a_trusted_clock_rows_have_no_time_and_nothing_is_uploaded(
    simulator: Simulator, fault: str
) -> None:
    report = simulator.run(f"{fault}\nntp down\nadvance 301s")
    assert [(row["epoch"], row["timestamp"]) for row in report.readings] == [("", "")] * 5
    assert [int(row["uptime_s"]) for row in report.readings] == [60, 120, 180, 240, 300]
    assert report.readings[0]["voltage1"] == "240.1"
    assert report.uploads == []
    assert "CLOCK NOT SET eduroam" in report.pages[-1]


@pytest.mark.parametrize("fault", UNTRUSTED)
def test_network_time_makes_the_clock_trusted(simulator: Simulator, fault: str) -> None:
    report = simulator.run(f"{fault}\nntp down\nadvance 5m\nntp up\nadvance 5m")
    known = [row["epoch"] for row in report.readings if row["epoch"]]
    assert len(known) >= 4
    assert list(report.database) == known
    assert ("clock_set", "ntp") in [(event["event"], event["detail"]) for event in report.events]


def test_network_time_corrects_the_rtc_in_malaysian_time(simulator: Simulator) -> None:
    report = simulator.run("rtc fast 180s\nadvance 10m")
    (setting,) = report.of("rtc_set")
    assert setting["time"].startswith("2026-12-31T13:59:")
    assert max(map(abs, report.clock_errors)) <= 1
    details = {event["event"]: event["detail"] for event in report.events}
    assert details["clock_corrected"] == "-180 s"


def test_a_clock_set_back_does_not_repeat_minutes(simulator: Simulator) -> None:
    report = simulator.run("wifi all down\nrtc fast 5m\nadvance 10m\nwifi all up\nadvance 20m")
    minutes = [int(row["epoch"]) // 60 for row in report.readings]
    assert len(minutes) == len(set(minutes))
    assert not any(upload["overwrote"] for upload in report.uploads)


def test_a_rtc_that_lost_power_is_set_from_the_network(simulator: Simulator) -> None:
    report = simulator.run("rtc lost_power\nadvance 5m\nwifi all down\nreboot power_on\nadvance 5m")
    assert len(report.of("rtc_set")) == 1
    assert all(row["epoch"] for row in report.readings[-4:])


def test_a_rtc_connected_later_is_used(simulator: Simulator) -> None:
    report = simulator.run("rtc missing\nwifi all down\nadvance 5m\nrtc present\nadvance 5m")
    assert report.readings[-1]["epoch"]
    assert ("clock_set", "rtc") in [(event["event"], event["detail"]) for event in report.events]


def test_the_rtc_keeps_a_long_outage_on_time(simulator: Simulator) -> None:
    report = simulator.run("crystal 200\nwifi all down\nadvance 1d")
    assert max(map(abs, report.clock_errors)) <= 2


def test_a_rtc_that_goes_wrong_is_ignored_while_network_time_works(simulator: Simulator) -> None:
    report = simulator.run("advance 65m\nrtc fast 1h\nadvance 5h")
    assert max(map(abs, report.clock_errors)) <= 1


@pytest.mark.parametrize("before", ["", "advance 3h\n"])
def test_one_wrong_answer_of_the_rtc_does_not_move_the_clock(
    simulator: Simulator, before: str
) -> None:
    report = simulator.run(f"wifi all down\n{before}rtc misread 10h\nadvance 1d")
    assert max(map(abs, report.clock_errors)) <= 1
    assert len(report.readings) == pytest.approx(len(report.of("measured")), abs=1)


def test_a_rtc_that_fails_later_does_not_stop_the_clock(simulator: Simulator) -> None:
    report = simulator.run("wifi all down\nadvance 5m\nrtc missing\nadvance 3h")
    assert all(row["epoch"] for row in report.readings)
    assert len(report.readings) == 185
