import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from firmware.tests.probe import QUICK, Probe

NAMES = st.sampled_from(["idToken", "localId", "message", "other"])
TEXTS = st.text(
    st.characters(exclude_categories=["Cs", "Cc"]) | st.sampled_from('"\\/\n\r\t\b\f'), max_size=20
)
VALUES = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), TEXTS),
    lambda children: st.lists(children, max_size=3) | st.dictionaries(NAMES, children, max_size=3),
    max_leaves=8,
)


def hexed(text: str) -> str:
    return "x" + text.encode("utf-8").hex()


def first_text(value: object, name: str) -> str | None:
    if isinstance(value, dict):
        for key, child in value.items():
            if key == name and isinstance(child, str):
                return child
            found = first_text(child, name)
            if found is not None:
                return found
    if isinstance(value, list):
        for child in value:
            found = first_text(child, name)
            if found is not None:
                return found
    return None


@QUICK
@given(st.lists(st.text(max_size=40), min_size=1, max_size=20))
def test_any_text_can_be_put_into_json(probe: Probe, texts: list[str]) -> None:
    answers = probe.ask(f"json_text {hexed(text)}" for text in texts)
    assert [json.loads(answer["json"]) for answer in answers] == texts


@QUICK
@given(st.dictionaries(NAMES, VALUES, max_size=4), NAMES, st.sampled_from([None, 2]))
def test_a_named_text_is_found_wherever_it_is(
    probe: Probe, document: dict[str, object], name: str, indent: int | None
) -> None:
    text = json.dumps(document, indent=indent, ensure_ascii=False)
    answer = probe.ask_one(f"find_text {hexed(name)} {hexed(text)}")
    expected = first_text(document, name)
    assert answer == {"found": expected is not None, "text": expected or ""}


def test_names_inside_a_text_are_not_mistaken_for_fields(probe: Probe) -> None:
    text = json.dumps({"displayName": '"idToken": "fake"', "idToken": "real"})
    assert probe.ask_one(f"find_text {hexed('idToken')} {hexed(text)}")["text"] == "real"


@pytest.mark.parametrize(
    "text", ["", "{", '{"idToken"', '{"idToken":', '{"idToken": "cut', "<html>"]
)
def test_broken_answers_contain_no_text(probe: Probe, text: str) -> None:
    assert probe.ask_one(f"find_text {hexed('idToken')} {hexed(text)}")["found"] is False
