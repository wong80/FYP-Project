import math
from collections import deque

from hypothesis import given
from hypothesis import strategies as st

from firmware.tests.probe import QUICK, Probe

CAPACITY = 5
BYTES_PER_READING = 36
PHASE = st.one_of(
    st.just((math.nan, 0.0, 0.0)),
    st.tuples(
        st.floats(0, 6553.5, width=32), st.floats(0, 4e6, width=32), st.floats(0, 4e8, width=32)
    ),
)


@QUICK
@given(st.lists(st.booleans(), max_size=80))
def test_the_queue_never_reorders_duplicates_or_loses_what_fits(
    probe: Probe, steps: list[bool]
) -> None:
    model: deque[int] = deque(maxlen=CAPACITY)
    words, taken, lost = [], [], 0
    for number, is_new in enumerate(steps):
        words.append(str(number) if is_new else "take")
        if is_new:
            lost += len(model) == CAPACITY
            model.append(number)
        elif model:
            taken.append(model.popleft())
    answer = probe.ask_one(" ".join(["queue", *words]))
    assert answer == {"taken": taken, "waiting": list(model), "lost": lost}


@QUICK
@given(st.integers(0, 2**32 - 1), st.lists(PHASE, min_size=1, max_size=3))
def test_a_waiting_reading_is_small_and_comes_back_unchanged(
    probe: Probe, epoch: int, phases: list[tuple[float, float, float]]
) -> None:
    values = " ".join(str(value) for phase in phases for value in phase)
    answer = probe.ask_one(f"queued_reading {epoch} 0 {values}")
    assert answer["after"] == answer["before"]
    assert answer["bytes"] == BYTES_PER_READING
