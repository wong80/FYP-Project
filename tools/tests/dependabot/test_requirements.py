import re
from itertools import product

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from packaging.specifiers import SpecifierSet

from tools.dependabot.plan import FixError
from tools.dependabot.requirements import raise_requirement
from tools.dependabot.versions import parse_python


@pytest.mark.parametrize(
    ("requirement", "patched", "expected"),
    [
        ("requests==2.30.0", "2.32.0", "requests==2.32.0"),
        ("requests===2.30.0", "2.32.0", "requests===2.32.0"),
        ("requests>=2.30", "2.32.0", "requests>=2.32.0"),
        ("requests>2.30", "2.32.0", "requests>=2.32.0"),
        ("requests ~= 2.28.1", "2.28.4", "requests ~= 2.28.4"),
        ("requests~=2.28", "2.32.0", "requests~=2.32"),
        ("requests~=2.28", "2.32.4", "requests~=2.32,>=2.32.4"),
        ("requests~=2.28,!=2.30", "2.32.4", "requests~=2.32,>=2.32.4,!=2.30"),
        ("requests~=2.28", "2.32.0rc1", "requests~=2.32rc1"),
        ("requests~=2.28", "2.32.4rc1", "requests~=2.32,>=2.32.4rc1"),
        ("requests>=1.2,<2", "1.9.1", "requests>=1.9.1,<2"),
        ("requests<2,>=1.2", "1.9.1", "requests<2,>=1.9.1"),
        ("requests >= 1.2, < 2", "1.9.1", "requests >= 1.9.1, < 2"),
        ("requests<2", "1.9.1", "requests>=1.9.1,<2"),
        ("requests!=1.5,>=1.2", "1.9.1", "requests!=1.5,>=1.9.1"),
        ("requests==1.2.*", "1.2.9", "requests>=1.2.9,==1.2.*"),
        ("requests (>=1.2,<2)", "1.9.1", "requests (>=1.9.1,<2)"),
        ("requests", "1.9.1", "requests>=1.9.1"),
        ("requests[socks]", "1.9.1", "requests[socks]>=1.9.1"),
        (
            'Requests[security, socks]>=1.2 ; python_version < "3.13"',
            "1.9.1",
            'Requests[security, socks]>=1.9.1 ; python_version < "3.13"',
        ),
        (
            "requests ; sys_platform == 'win32'",
            "1.9.1",
            "requests>=1.9.1 ; sys_platform == 'win32'",
        ),
    ],
)
def test_the_minimum_rises_and_everything_else_stays(
    requirement: str, patched: str, expected: str
) -> None:
    raised = raise_requirement(requirement, parse_python(patched))
    assert (raised.text, raised.lifted) == (expected, False)


@pytest.mark.parametrize(
    ("requirement", "patched", "expected"),
    [
        ("requests>=1.2,<2", "2.5.0", "requests>=2.5.0,<3"),
        ("requests<2,>=1.2", "2.5.0", "requests<3,>=2.5.0"),
        ("ziglang>=0.17,<0.18", "0.18.1", "ziglang>=0.18.1,<0.19"),
        ("requests>=1.2,<=1.9", "2.5.0", "requests>=2.5.0,<=2.5.0"),
        ("requests<2", "2.0.0", "requests>=2.0.0,<3"),
        ("requests<2", "2.0.0rc1", "requests>=2.0.0rc1,<3"),
        ("requests~=1.4", "2.5.3", "requests~=2.5,>=2.5.3"),
        ("requests~=1.4.2", "1.5.0", "requests~=1.5.0"),
        ("requests==1.2.*", "1.3.4", "requests>=1.3.4,==1.3.*"),
        ("requests~=1.4", "2", "requests~=2.0"),
        ("requests==1.2.*", "2", "requests==2.0.*"),
    ],
)
def test_an_upper_limit_moves_only_when_it_excludes_the_patched_version(
    requirement: str, patched: str, expected: str
) -> None:
    raised = raise_requirement(requirement, parse_python(patched))
    assert (raised.text, raised.lifted) == (expected, True)


@pytest.mark.parametrize(
    "requirement",
    [
        "requests==2.33.0",
        "requests>=2.33",
        "requests>=2.32",
        "requests>2.32.0",
        "requests~=2.33",
        "requests==3.*",
        "requests>=2.0,==2.33.1",
        "requests==2.33.0+cu118",
    ],
)
def test_a_version_is_never_lowered(requirement: str) -> None:
    raised = raise_requirement(requirement, parse_python("2.32.0"))
    assert (raised.text, raised.lifted) == (requirement, False)


@pytest.mark.parametrize(
    ("requirement", "before"),
    [
        ("requests==2.30.0", "2.30.0"),
        ("requests<3,>=2.1", "2.1"),
        ("requests~=2.28", "2.28"),
        ("requests==1.2.*", "1.2.*"),
        ("requests<3", None),
        ("requests", None),
    ],
)
def test_the_old_minimum_is_reported_for_the_title(requirement: str, before: str | None) -> None:
    assert raise_requirement(requirement, parse_python("2.32.0")).before == before


@pytest.mark.parametrize(
    ("requirement", "reason"),
    [
        ("requests @ https://example.com/requests.zip", "range"),
        ("requests>=1.2,!=2.32.0", "excludes"),
        ("requests>=1.2,!=2.32.*", "excludes"),
        ("torch==2.0.0+cu118", "local build"),
        ("requests>=two", "not a version"),
        ("requests=>2", "range"),
        ("requests>=1.2 <2", "range"),
        ("requests~=2", "range"),
    ],
)
def test_an_entry_that_cannot_be_raised_safely_is_an_error(requirement: str, reason: str) -> None:
    with pytest.raises((FixError, ValueError), match=reason):
        raise_requirement(requirement, parse_python("2.32.0"))


EXACT_PIN = re.compile(r"==[\d.]+(?:,|$)")
GRID = tuple(f"{major}.{minor}.{patch}" for major, minor, patch in product(range(4), repeat=3))
version = st.sampled_from(GRID)
short = version.map(lambda text: text.rpartition(".")[0])
clause = st.one_of(
    st.builds("{}{}".format, st.sampled_from([">=", ">", "<", "<=", "!=", "=="]), version),
    st.builds("{}{}".format, st.sampled_from([">=", "<", "~="]), short),
    st.builds("~={}".format, version),
    st.builds("=={}.*".format, short),
)


@given(st.lists(clause, max_size=3).map(",".join), version)
def test_the_new_range_accepts_the_patched_version_and_nothing_older(
    clauses: str, patched: str
) -> None:
    exclusions = ",".join(part for part in clauses.split(",") if part.startswith("!="))
    assume(patched in SpecifierSet(exclusions))
    raised = raise_requirement(f"requests{clauses}", parse_python(patched))
    old, new = SpecifierSet(clauses), SpecifierSet(raised.text.removeprefix("requests"))
    floor = parse_python(patched)
    untouched = raised.text == f"requests{clauses}"
    assert untouched or patched in new, raised.text
    for candidate in GRID:
        if parse_python(candidate) < floor:
            assert candidate not in new, f"{raised.text} still allows {candidate}"
        elif patched in old and not EXACT_PIN.search(clauses):
            assert (candidate in new) == (candidate in old), f"{raised.text} and {candidate}"
