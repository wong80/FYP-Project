from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from firmware.tests.probe import QUICK, Probe

MALAYSIA = timezone(timedelta(hours=8))
FIRST = int(datetime(2000, 1, 1, tzinfo=UTC).timestamp())
LAST = int(datetime(2099, 12, 31, tzinfo=UTC).timestamp())
EPOCHS = st.integers(FIRST, LAST)


@QUICK
@given(st.lists(EPOCHS, min_size=1, max_size=40))
def test_an_epoch_is_written_as_malaysian_time_with_its_offset(
    probe: Probe, epochs: list[int]
) -> None:
    answers = probe.ask(f"timestamp {epoch}" for epoch in epochs)
    assert [answer["timestamp"] for answer in answers] == [
        datetime.fromtimestamp(epoch, MALAYSIA).isoformat() for epoch in epochs
    ]


@QUICK
@given(st.lists(EPOCHS, min_size=1, max_size=40))
def test_malaysian_time_from_the_rtc_becomes_the_right_epoch(
    probe: Probe, epochs: list[int]
) -> None:
    local = [datetime.fromtimestamp(epoch, MALAYSIA) for epoch in epochs]
    answers = probe.ask(f"epoch {time:%Y %m %d %H %M %S}" for time in local)
    assert [answer["epoch"] for answer in answers] == epochs


@pytest.mark.parametrize(
    "fields",
    [
        "2026 0 1 0 0 0",
        "2026 13 1 0 0 0",
        "2026 1 0 0 0 0",
        "2026 4 31 0 0 0",
        "2026 2 29 0 0 0",
        "2100 2 29 0 0 0",
        "2026 1 1 24 0 0",
        "2026 1 1 0 60 0",
        "2026 1 1 0 0 60",
        "2026 1 1 -1 0 0",
        "2165 165 165 165 165 85",
    ],
)
def test_impossible_dates_are_recognised(probe: Probe, fields: str) -> None:
    assert probe.ask_one(f"valid {fields}") == {"valid": False}


@pytest.mark.parametrize("fields", ["2028 2 29 23 59 59", "2000 2 29 0 0 0", "2026 12 31 14 0 0"])
def test_possible_dates_are_accepted(probe: Probe, fields: str) -> None:
    assert probe.ask_one(f"valid {fields}") == {"valid": True}
