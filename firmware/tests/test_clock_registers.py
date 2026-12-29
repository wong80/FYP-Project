from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from firmware.tests.probe import QUICK, Probe

MALAYSIA = timezone(timedelta(hours=8))
FIRST = int(datetime(2000, 1, 1, tzinfo=MALAYSIA).timestamp())
LAST = int(datetime(2099, 12, 31, 23, 59, 59, tzinfo=MALAYSIA).timestamp())
TIMES = st.integers(FIRST, LAST).map(lambda epoch: datetime.fromtimestamp(epoch, MALAYSIA))


def registers(time: datetime) -> str:
    numbers = (time.second, time.minute, time.hour, time.isoweekday(), time.day, time.month)
    return " ".join(f"{number:02d}" for number in (*numbers, time.year % 100))


@QUICK
@given(st.lists(TIMES, min_size=1, max_size=40))
def test_time_is_written_as_the_chip_stores_it(probe: Probe, times: list[datetime]) -> None:
    answers = probe.ask(f"clock_registers {time:%Y %m %d %H %M %S}" for time in times)
    assert [answer["registers"] for answer in answers] == [registers(time) for time in times]


@QUICK
@given(st.lists(TIMES, min_size=1, max_size=40))
def test_time_is_read_back_from_the_chip(probe: Probe, times: list[datetime]) -> None:
    answers = probe.ask(f"clock_time {registers(time)}" for time in times)
    assert [answer["time"] for answer in answers] == [
        f"{time.year} {time.month} {time.day} {time.hour} {time.minute} {time.second}"
        for time in times
    ]


def test_century_flag_in_the_month_is_ignored(probe: Probe) -> None:
    assert probe.ask_one("clock_time 30 59 13 04 31 92 26") == {
        "time": "2026 12 31 13 59 30",
        "valid": True,
    }


@pytest.mark.parametrize(
    "content",
    [
        "FF FF FF FF FF FF FF",
        "00 00 00 00 00 00 00",
        "1F 59 13 04 31 12 26",
        "30 A9 13 04 31 12 26",
        "30 59 51 04 31 12 26",
        "30 59 13 04 31 1A 26",
    ],
)
def test_content_that_is_no_time_is_never_taken_for_one(probe: Probe, content: str) -> None:
    assert probe.ask_one(f"clock_time {content}")["valid"] is False
