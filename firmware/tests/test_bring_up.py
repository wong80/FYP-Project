import re

import pytest

from firmware.tests.device import Board, BoardBuilder, BoardLog


def printed(log: BoardLog) -> list[str]:
    return [text.removeprefix("uart0 text ").strip() for text in log.about("uart0 text")]


@pytest.fixture(scope="session")
def meters(boards: BoardBuilder) -> Board:
    return boards.flash("check_meters")


@pytest.fixture(scope="session")
def screen_clock(boards: BoardBuilder) -> Board:
    return boards.flash("check_screen_clock")


@pytest.fixture(scope="session")
def sd_card(boards: BoardBuilder) -> Board:
    return boards.flash("check_sd_card")


def test_meter_check_keeps_the_usb_console_and_tries_every_wiring(meters: Board) -> None:
    log = meters.run("meter 33 32 240.1 412.345 89120.4", seconds=1)
    assert log.about("uart0 begin") == ["uart0 begin 115200 rx=-1 tx=-1"]
    assert log.about("uart1 begin")[:4] == [
        "uart1 begin 9600 rx=33 tx=32",
        "uart1 begin 9600 rx=26 tx=25",
        "uart1 begin 9600 rx=13 tx=12",
        "uart1 begin 9600 rx=14 tx=12",
    ]


def test_meter_check_says_which_receive_pin_meter_3_really_uses(meters: Board) -> None:
    lines = printed(meters.run("meter 14 12 241.0 398.75 85100.9", seconds=1))
    assert "meter 3 on RX 13, TX 12: no answer" in lines
    assert "meter 3 on RX 14, TX 12: 241.0 V, 398.750 A, 85100.9 W" in lines


def test_screen_and_clock_check_shows_the_time(screen_clock: Board) -> None:
    log = screen_clock.run("screen", "rtc 1798725570 0", seconds=2)
    assert "clock: 2026-12-31 13:59:30" in printed(log)
    assert "screen: shows the same time" in printed(log)
    assert "13:59:3" in log.about("screen |")[-1]


def test_screen_and_clock_check_names_what_is_missing(screen_clock: Board) -> None:
    lines = printed(screen_clock.run(seconds=2))
    assert "clock: no answer" in lines
    assert "screen: no answer" in lines


def test_clock_that_lost_power_is_reported(screen_clock: Board) -> None:
    lines = printed(screen_clock.run("rtc 1798725570 1", seconds=2))
    assert "clock: 2026-12-31 13:59:30, but it lost power and must be set" in lines


def test_clock_is_set_from_a_typed_malaysian_time(screen_clock: Board) -> None:
    log = screen_clock.run("rtc 0 1", "type 2026-12-29 14:05:00", seconds=3)
    assert log.about("rtc set") == ["rtc set 2026-12-29T14:05:00+08:00"]
    assert any(re.fullmatch(r"clock: 2026-12-29 14:05:0\d", line) for line in printed(log))


@pytest.mark.parametrize("typed", ["nonsense", "2026-13-29 14:05:00", "1999-12-29 14:05:00"])
def test_an_impossible_time_never_reaches_the_clock(screen_clock: Board, typed: str) -> None:
    log = screen_clock.run("rtc 1798725570 0", f"type {typed}", seconds=2)
    assert log.about("rtc set") == []
    assert any("YYYY-MM-DD HH:MM:SS" in line for line in printed(log))


def test_card_check_reports_a_missing_card_and_keeps_trying(sd_card: Board) -> None:
    log = sd_card.run(seconds=10)
    assert printed(log).count("card: no answer") >= 2
    assert log.about("spi begin")[0] == "spi begin clock=18 miso=19 mosi=23 select=5"


def test_card_check_shows_the_size_and_a_card_that_cannot_be_written(sd_card: Board) -> None:
    lines = printed(sd_card.run("card", seconds=1))
    assert "card: 7580 MB" in lines
    assert "write: failed" in lines
