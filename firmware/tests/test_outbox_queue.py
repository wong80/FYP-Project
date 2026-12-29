from collections import deque

from hypothesis import given
from hypothesis import strategies as st

from firmware.tests.probe import QUICK, Probe

CAPACITY = 5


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
