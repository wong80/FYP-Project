import csv
import io
import json
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from firmware.tests.contract import CARD_HEADER, CARD_ROWS, FIELDS, READING, samples
from firmware.tests.probe import QUICK, Probe

DECIMALS = {"voltage": 1, "current": 3, "power": 1}
VOLTS = st.floats(min_value=0, max_value=6553.5, width=32)
METER_VALUES = st.floats(min_value=0, max_value=100_000, width=32)
ANY_VALUES = st.one_of(METER_VALUES, st.floats(width=32), st.just(math.nan))
PHASE = st.tuples(VOLTS, METER_VALUES, METER_VALUES)
ODD_PHASE = st.tuples(ANY_VALUES, ANY_VALUES, ANY_VALUES)


def reading_question(epoch: int | str, uptime: int, values: list[float]) -> str:
    return " ".join(["reading", str(epoch), str(uptime), *(str(value) for value in values)])


def test_the_card_header_is_the_one_in_the_contract(probe: Probe) -> None:
    assert probe.ask_one("headers")["readings"] == CARD_HEADER


@pytest.mark.parametrize("row", CARD_ROWS)
def test_card_rows_match_the_contract_samples(probe: Probe, row: str) -> None:
    epoch, _, uptime, *values = row.split(",")
    question = reading_question(
        epoch or "-", int(uptime), [float(value or "nan") for value in values]
    )
    assert probe.ask_one(question)["row"] == row


@pytest.mark.parametrize(
    ("name", "key"),
    [
        (name, key)
        for name in ("three-phase.json", "meter-2-silent.json", "single-phase.json")
        for key in samples(name)
    ],
)
def test_uploaded_values_match_the_contract_samples(probe: Probe, name: str, key: str) -> None:
    expected = samples(name)[key]
    values = [float(expected.get(field, "nan")) for field in FIELDS]
    answer = json.loads(probe.ask_one(reading_question(key, 0, values))["json"])
    assert answer == expected
    assert list(answer) == list(expected)


@QUICK
@given(st.lists(ODD_PHASE, min_size=1, max_size=3), st.integers(0, 4_000_000_000))
def test_every_uploaded_value_fits_the_schema(
    probe: Probe, phases: list[tuple[float, float, float]], epoch: int
) -> None:
    values = [value for phase in phases for value in phase]
    answer = probe.ask_one(reading_question(epoch, 0, values))
    READING.validate(json.loads(answer["json"]))


@QUICK
@given(st.lists(PHASE, min_size=3, max_size=3))
def test_numbers_keep_the_resolution_of_the_meter(
    probe: Probe, phases: list[tuple[float, float, float]]
) -> None:
    values = [value for phase in phases for value in phase]
    answer = probe.ask_one(reading_question(1_798_696_800, 61, values))
    uploaded = json.loads(answer["json"])
    (logged,) = csv.DictReader(io.StringIO(f"{CARD_HEADER}\n{answer['row']}\n"))
    for field, value in zip(FIELDS, values, strict=True):
        decimals = DECIMALS[field[:-1]]
        assert uploaded[field] == pytest.approx(value, abs=0.5001 * 10**-decimals)
        assert float(logged[field]) == uploaded[field]
        assert len(logged[field].partition(".")[2]) == decimals


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, -0.1, 1e30])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_one_impossible_number_silences_the_whole_meter(
    probe: Probe, bad: float, position: int
) -> None:
    values = [230.0, 5.0, 1150.0]
    values[position] = bad
    answer = probe.ask_one(reading_question("-", 7, values))
    assert answer["row"] == ",,7,,,,,,,,,"


@QUICK
@given(st.text(max_size=30), st.text(max_size=80))
def test_event_rows_survive_any_text(probe: Probe, event: str, detail: str) -> None:
    hexed = " ".join("x" + text.encode("utf-8").hex() for text in (event, detail))
    header = probe.ask_one("headers")["events"]
    row = probe.ask_one(f"event 1798696800 61 {hexed}")["row"]
    parsed = list(csv.DictReader(io.StringIO(f"{header}\n{row}\n", newline="")))
    assert parsed == [
        {
            "epoch": "1798696800",
            "timestamp": "2026-12-31T14:00:00+08:00",
            "uptime_s": "61",
            "event": event,
            "detail": detail,
        }
    ]
