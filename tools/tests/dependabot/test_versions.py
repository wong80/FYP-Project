from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st
from packaging.version import Version as Reference

from tools.dependabot.versions import (
    Parse,
    VersionError,
    next_limit,
    parse_python,
    parse_semantic,
    within,
)

PYTHON_ORDER = (
    "0.9",
    "1.0.dev1",
    "1.0a1.dev1",
    "1.0a1",
    "1.0b2",
    "1.0rc1",
    "1.0",
    "1.0+abc",
    "1.0+5",
    "1.0.post1.dev1",
    "1.0.post1",
    "1.9.2",
    "1.10.0",
    "2023.7.22",
    "1!0.1",
)
SEMANTIC_ORDER = (
    "0.0.0-20220314234659-1baeb1ce4c0b",
    "0.0.0-20230101000000-000000000000",
    "0.17.0",
    "1.0.0-alpha",
    "1.0.0-alpha.1",
    "1.0.0-alpha.beta",
    "1.0.0-beta",
    "1.0.0-beta.2",
    "1.0.0-beta.11",
    "1.0.0-rc.1",
    "1.0.0",
    "1.9.2",
    "1.10.0",
    "4.8.1",
    "4.8.1.1",
)
NOT_VERSIONS = (
    "",
    "latest",
    "1.0 ",
    "1.0\n",
    "-1.0",
    "--pre",
    "1..0",
    "1.0;touch pwned",
    "$(id)",
    "1.0 || 2.0",
    "\uff11.\uff10",
    "1.0/../2",
)


@pytest.mark.parametrize(
    ("order", "parse"), [(PYTHON_ORDER, parse_python), (SEMANTIC_ORDER, parse_semantic)]
)
def test_versions_sort_by_their_own_rules_and_not_as_text(
    order: tuple[str, ...], parse: Parse
) -> None:
    for lower, higher in pairwise(order):
        assert parse(lower) < parse(higher), f"{lower} should come before {higher}"
    assert [str(version) for version in sorted(map(parse, reversed(order)))] == list(order)


@pytest.mark.parametrize(
    ("first", "second", "parse"),
    [
        ("1.0", "1.0.0", parse_python),
        ("v1.2", "1.2.0", parse_python),
        ("1.0-alpha.1", "1.0a1", parse_python),
        ("1.0beta2", "1.0b2", parse_python),
        ("1.0c1", "1.0rc1", parse_python),
        ("1.0pre1", "1.0rc1", parse_python),
        ("1.0-preview.1", "1.0rc1", parse_python),
        ("1.0a", "1.0a0", parse_python),
        ("1.0-1", "1.0.post1", parse_python),
        ("1.0.dev", "1.0.dev0", parse_python),
        ("v1.2.3", "1.2.3", parse_semantic),
        ("1.2", "1.2.0.0", parse_semantic),
        ("2.0.0+incompatible", "2.0.0", parse_semantic),
    ],
)
def test_different_spellings_of_one_version_are_equal(
    first: str, second: str, parse: Parse
) -> None:
    assert parse(first) == parse(second)
    assert str(parse(first)) == first


@pytest.mark.parametrize("text", NOT_VERSIONS)
@pytest.mark.parametrize("parse", [parse_python, parse_semantic])
def test_anything_else_is_rejected(parse: Parse, text: str) -> None:
    with pytest.raises(VersionError):
        parse(text)


STAGES = ("a", "alpha", "b", "beta", "c", "rc", "pre", "preview")
numbers = st.integers(min_value=0, max_value=12)
serial = st.one_of(st.just(""), numbers)
release = st.lists(numbers, min_size=1, max_size=4).map(lambda parts: ".".join(map(str, parts)))
python_versions = st.builds(
    lambda epoch, body, stage, post, dev, local: f"{epoch}{body}{stage}{post}{dev}{local}",
    st.sampled_from(["", "", "", "1!"]),
    release,
    st.one_of(st.just(""), st.builds("{}{}".format, st.sampled_from(STAGES), serial)),
    st.one_of(st.just(""), numbers.map(".post{}".format)),
    st.one_of(st.just(""), numbers.map(".dev{}".format)),
    st.sampled_from(["", "", "+cpu", "+cu118", "+2.local", "+local.2"]),
)


@given(python_versions, python_versions)
def test_python_ordering_agrees_with_the_packaging_library(first: str, second: str) -> None:
    ours, reference = (
        (parse_python(first), parse_python(second)),
        (
            Reference(first),
            Reference(second),
        ),
    )
    assert (ours[0] < ours[1]) == (reference[0] < reference[1])
    assert (ours[0] == ours[1]) == (reference[0] == reference[1])
    assert ours[0].prerelease == reference[0].is_prerelease


@pytest.mark.parametrize(
    ("bounds", "inside", "outside"),
    [
        (">= 2.0.0, < 2.0.2", ("2.0.0", "2.0.1", "2.0.2-rc.1"), ("1.9.9", "2.0.2", "3.0.0")),
        ("< 1.10.0", ("1.9.9", "0.1.0"), ("1.10.0", "1.11.0")),
        ("<= 4.17.20", ("4.17.20", "4.2.0"), ("4.17.21",)),
        ("> 1.0.0, <= 1.5.0", ("1.0.1", "1.5.0"), ("1.0.0", "1.5.1")),
        ("= 3.1.0", ("3.1.0",), ("3.0.9", "3.1.1")),
        (">= 2.0.0,<2.0.2", ("2.0.1",), ("2.0.2",)),
    ],
)
def test_vulnerable_ranges_use_the_notation_of_the_alerts_api(
    bounds: str, inside: tuple[str, ...], outside: tuple[str, ...]
) -> None:
    for version in inside:
        assert within(bounds, parse_semantic(version), parse_semantic), version
    for version in outside:
        assert not within(bounds, parse_semantic(version), parse_semantic), version


@pytest.mark.parametrize("bounds", ["", "2.0.0", "~> 2.0", "< 2.0.0 || > 3", "< two"])
def test_an_unknown_range_notation_is_an_error_and_not_a_guess(bounds: str) -> None:
    with pytest.raises(VersionError):
        within(bounds, parse_semantic("1.0.0"), parse_semantic)


@pytest.mark.parametrize(
    ("limit", "patched", "expected"),
    [
        ("2", "2.5", "3"),
        ("2.0", "2.5.1", "3.0"),
        ("2.0.0", "2.5.1", "3.0.0"),
        ("0.18", "0.18.1", "0.19"),
        ("1.10", "2.3.1", "2.4"),
        ("2.0.5", "2.0.7", "2.0.8"),
        ("2.0.5", "3.1", "3.1.1"),
        ("2", "2.0rc1", "3"),
    ],
)
def test_a_limit_moves_one_step_past_the_patched_version_at_its_own_precision(
    limit: str, patched: str, expected: str
) -> None:
    moved = next_limit(parse_python(limit), parse_python(patched))
    assert moved == expected
    assert parse_python(patched) < parse_python(moved)
