from collections import Counter

from hypothesis import given
from hypothesis import strategies as st

from firmware.tests.probe import QUICK, Probe

NOON = 1_798_689_600


def steps(count: int, largest_jump: int) -> st.SearchStrategy[list[tuple[int, int]]]:
    jump = st.just(0) | st.integers(-largest_jump, largest_jump)
    return st.lists(st.tuples(st.integers(1, 200), jump), min_size=1, max_size=count)


JUMPS_WITHIN_A_DAY = steps(60, 1_200) | steps(11, 7_200)


def due_minutes(probe: Probe, moments: list[tuple[int | None, int]]) -> list[int | None]:
    words = " ".join(f"{'-' if epoch is None else epoch} {uptime}" for epoch, uptime in moments)
    answers = probe.ask_one(f"schedule {words}")["due"]
    return [
        None if epoch is None else epoch // 60
        for (epoch, _), due in zip(moments, answers, strict=True)
        if due
    ]


def test_every_full_minute_after_the_start_is_sampled_once(probe: Probe) -> None:
    moments: list[tuple[int | None, int]] = [
        (NOON + 25 + second, 3 + second) for second in range(3 * 3600)
    ]
    first = NOON // 60
    assert due_minutes(probe, moments) == list(range(first + 1, first + 181))


@QUICK
@given(JUMPS_WITHIN_A_DAY)
def test_no_minute_is_sampled_twice_however_the_clock_jumps(
    probe: Probe, jumps: list[tuple[int, int]]
) -> None:
    moments: list[tuple[int | None, int]] = []
    epoch, uptime = NOON, 0
    for passed, jump in jumps:
        epoch += passed + jump
        uptime += passed
        moments.append((epoch, uptime))
    sampled = Counter(due_minutes(probe, moments))
    assert all(count == 1 for count in sampled.values())


def test_minutes_the_device_was_busy_are_not_made_up(probe: Probe) -> None:
    moments: list[tuple[int | None, int]] = [
        (NOON, 10),
        (NOON + 60, 70),
        (NOON + 400, 410),
        (NOON + 401, 411),
    ]
    assert due_minutes(probe, moments) == [NOON // 60 + 1, NOON // 60 + 6]


def test_without_a_clock_there_is_one_sample_per_minute_of_uptime(probe: Probe) -> None:
    moments: list[tuple[int | None, int]] = [(None, second) for second in range(600)]
    assert len(due_minutes(probe, moments)) == 9


def test_the_minute_in_which_the_clock_becomes_known_is_not_sampled_again(probe: Probe) -> None:
    moments: list[tuple[int | None, int]] = [
        (None, 59),
        (None, 60),
        (NOON + 5, 61),
        (NOON + 30, 86),
        (NOON + 60, 116),
    ]
    assert due_minutes(probe, moments) == [None, NOON // 60 + 1]


def test_a_minute_from_another_day_does_not_block_todays(probe: Probe) -> None:
    day = 86_400
    moments: list[tuple[int | None, int]] = [
        (NOON + 5 * day, 1),
        (NOON + 5 * day + 60, 61),
        (NOON + 60, 62),
        (NOON + 120, 122),
    ]
    first = NOON // 60
    assert due_minutes(probe, moments) == [first + 5 * 1440 + 1, first + 1, first + 2]
