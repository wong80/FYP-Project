import pytest

from firmware.tests.contract import CARD_HEADER
from firmware.tests.simulation import Simulator, rows_of

OLD_LOG = (
    ", , , ,\r\nID,TimeStamp,Voltage1,Current1,Power1\r\n0,1/2/2025 9:5:3,240.10,1.20,288.90\r\n"
)


def test_the_log_starts_with_the_contract_header_and_uses_plain_line_ends(
    simulator: Simulator,
) -> None:
    content = simulator.run("advance 5m").card["/readings.csv"]
    assert content.splitlines()[0] == CARD_HEADER
    assert content.endswith("\n")
    assert "\r" not in content


def test_the_header_is_written_once_however_often_the_device_restarts(
    simulator: Simulator,
) -> None:
    report = simulator.run("advance 3m\nreboot power_on\nadvance 3m\nreboot brownout\nadvance 3m")
    assert report.card["/readings.csv"].count("epoch,") == 1
    assert len(report.readings) == 9
    assert report.card["/events.csv"].count("epoch,") == 1


def test_an_empty_file_gets_a_header_and_a_filled_one_does_not(simulator: Simulator) -> None:
    earlier = f"{CARD_HEADER}\n1798600000,2026-12-30T11:06:40+08:00,9,,,,,,,,,\n"
    filled = simulator.run("advance 2m", card={"readings.csv": earlier}).card["/readings.csv"]
    empty = simulator.run("advance 2m", card={"readings.csv": ""}).card["/readings.csv"]
    assert filled.startswith(earlier)
    assert filled.count(CARD_HEADER) == 1
    assert empty.startswith(CARD_HEADER)


def test_the_log_of_the_first_firmware_is_left_alone(simulator: Simulator) -> None:
    script = "advance 3m\nreboot power_on\nadvance 3m"
    report = simulator.run(script, card={"log.csv": OLD_LOG})
    assert report.card["/log.csv"] == OLD_LOG
    assert len(report.readings) == 6


@pytest.mark.parametrize("kept_bytes", [0, 1, 20, 95])
def test_a_line_cut_off_by_a_power_failure_does_not_spoil_the_next_one(
    simulator: Simulator, kept_bytes: int
) -> None:
    report = simulator.run(f"advance 100s\ncard tears {kept_bytes}\nadvance 3m")
    lines = report.card["/readings.csv"].splitlines()
    complete = [line for line in lines[1:] if line.count(",") == CARD_HEADER.count(",")]
    assert lines[0] == CARD_HEADER
    assert len(complete) >= 4
    assert len(lines) - 1 - len(complete) <= 1


def test_a_card_inserted_later_is_used_without_a_restart(simulator: Simulator) -> None:
    report = simulator.run("card missing\nadvance 10m\ncard present\nadvance 10m")
    (recovery,) = [event for event in report.events if event["event"] == "card_recovered"]
    missed = int(recovery["detail"].removesuffix(" readings missing"))
    assert missed + len(report.readings) == 20
    assert missed <= 11


@pytest.mark.parametrize(("removed_after", "missing"), [("5m", 0), ("325s", 1)])
def test_a_short_removal_only_costs_the_readings_taken_without_the_card(
    simulator: Simulator, removed_after: str, missing: int
) -> None:
    report = simulator.run(
        f"advance {removed_after}\ncard missing\nadvance 10s\ncard present\nadvance 5m"
    )
    assert len(report.uploads) - len(report.readings) == missing


@pytest.mark.parametrize("fault", ["card missing", "card full"])
def test_readings_are_uploaded_while_the_card_fails(simulator: Simulator, fault: str) -> None:
    report = simulator.run(f"advance 5m\n{fault}\nadvance 10m")
    assert len(report.uploads) == 15


def test_a_card_that_was_full_is_used_again_after_it_is_emptied(simulator: Simulator) -> None:
    report = simulator.run("advance 5m\ncard full\nadvance 10m\ncard emptied\nadvance 5m")
    assert len(report.readings) == pytest.approx(10, abs=1)
    kinds = [event["event"] for event in report.events]
    assert kinds.count("card_failed") == kinds.count("card_recovered") == 1


def test_every_reading_is_logged_even_when_nothing_answers(simulator: Simulator) -> None:
    script = "meter 1 silent\nmeter 2 silent\nmeter 3 silent\nadvance 3m"
    (row, *_) = simulator.run(script).readings
    assert row["epoch"] == "1798696800"
    assert {value for name, value in row.items() if name[-1] in "123"} == {""}


def test_the_file_layout_is_the_same_for_one_phase(simulator: Simulator) -> None:
    report = simulator.run("device single_phase\nadvance 2m")
    assert report.card["/readings.csv"].splitlines()[0] == CARD_HEADER
    assert rows_of(report.card["/readings.csv"])[0]["voltage1"] == "240.1"
    assert rows_of(report.card["/readings.csv"])[0]["voltage2"] == ""


@pytest.mark.proves("ADR-0009")
def test_every_computer_reports_the_files_of_the_card_in_the_same_order(
    simulator: Simulator,
) -> None:
    names = [f"{letter}.txt" for letter in "hgafbecd"]
    report = simulator.run("advance 1m", card=dict.fromkeys(names, ""))
    assert list(report.card) == sorted(report.card)
    assert len(report.card) > len(names)
