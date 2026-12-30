import ast
from pathlib import Path

import pytest

from tools.mutants.__main__ import main, survivors
from tools.mutants.changes import mutants

MODULE = """
from pkg.other import record

LIMIT = 3


def judge(count: int = 1, *, strict: bool = True) -> bool | None:
    record("judged")
    if strict and not count < LIMIT:
        return None
    return count + 1 > 2
"""
WEAK = """
from pkg.rules import judge


def test_something() -> None:
    judge(1)
"""
STRONG = """
import pytest

from pkg.other import seen
from pkg.rules import judge


@pytest.mark.parametrize(
    ("count", "strict", "answer"),
    [(1, True, False), (2, True, True), (3, True, None), (3, False, True), (4, True, None)],
)
def test_judge(count: int, strict: bool, answer: bool | None) -> None:
    seen.clear()
    assert judge(count, strict=strict) is answer
    assert seen == ["judged"]


def test_defaults() -> None:
    assert judge() is False
    assert judge(3) is None
"""
PROGRAM = """
import subprocess
import sys


def test_program() -> None:
    command = [sys.executable, "-m", "pkg.program"]
    assert subprocess.run(command, capture_output=True, text=True).stdout == "2\\n"
"""
SETTINGS = """
[pytest]
pythonpath = .
addopts = --import-mode=importlib
"""


def changes(source: str) -> set[str]:
    return {mutant.change for mutant in mutants(source)}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    package = tmp_path / "src" / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", "utf-8")
    (package / "rules.py").write_text(MODULE, "utf-8")
    (package / "other.py").write_text("seen = []\nrecord = seen.append\n", "utf-8")
    (tmp_path / "test_weak.py").write_text(WEAK, "utf-8")
    (tmp_path / "test_strong.py").write_text(STRONG, "utf-8")
    return tmp_path


def test_each_mutant_is_one_valid_change() -> None:
    found = list(mutants(MODULE))
    original = ast.dump(ast.parse(MODULE))
    trees = [ast.dump(ast.parse(mutant.source)) for mutant in found]
    assert original not in trees
    assert len(set(trees)) == len(trees)
    assert {mutant.line for mutant in found} == {4, 7, 8, 9, 11}


@pytest.mark.parametrize(
    ("source", "change"),
    [
        ("a < b", "a < b -> a <= b"),
        ("a >= b", "a >= b -> a > b"),
        ("a == b", "a == b -> a != b"),
        ("a is None", "a is None -> a is not None"),
        ("a in b", "a in b -> a not in b"),
        ("a + b", "a + b -> a - b"),
        ("a * b", "a * b -> a / b"),
        ("a & b", "a & b -> a | b"),
        ("a and b", "a and b -> a or b"),
        ("not a", "not a -> a"),
        ("~a", "~a -> a"),
        ("x = 24", "24 -> 25"),
        ("x = 0.5", "0.5 -> 1.5"),
        ("x = False", "False -> True"),
        ("if ready: x = a", "ready -> not ready"),
        ("x = a if ready else b", "ready -> not ready"),
        ("save(row)", "save(row) -> pass"),
        ("def f(): return a", "return a -> return None"),
        ("def f(): raise Broken", "raise Broken -> pass"),
    ],
)
def test_every_kind_of_mistake_is_tried(source: str, change: str) -> None:
    assert change in changes(source)


@pytest.mark.parametrize(
    "source",
    [
        "x: Literal[1] = a",
        "def f(a: Annotated[int, 3]) -> Literal[4]: ...",
        "@dataclass(frozen=True)\nclass A: ...",
        "log.info('done')",
        "'text'",
        "def f(): return None",
    ],
)
def test_changes_that_tests_cannot_or_need_not_notice_are_left_out(source: str) -> None:
    assert changes(source) == set()


def test_strong_tests_notice_every_mistake(project: Path) -> None:
    module = project / "src" / "pkg" / "rules.py"
    assert survivors(project, module, ["test_strong.py"]) == []


def test_mistakes_in_a_package_are_noticed_by_the_tests_inside_it(project: Path) -> None:
    package = (project / "src" / "pkg").rename(project / "pkg")
    (project / "pytest.ini").write_text(SETTINGS, "utf-8")
    (package / "tests").mkdir()
    (project / "test_strong.py").rename(package / "tests" / "test_strong.py")
    assert survivors(project, package / "rules.py", ["pkg/tests/test_strong.py"]) == []


def test_mistakes_are_noticed_by_tests_that_start_the_program(project: Path) -> None:
    package = (project / "src" / "pkg").rename(project / "pkg")
    (package / "program.py").write_text("print(1 + 1)\n", "utf-8")
    (project / "test_program.py").write_text(PROGRAM, "utf-8")
    assert survivors(project, package / "program.py", ["test_program.py"]) == []


def test_weak_tests_are_exposed_and_the_module_stays_untouched(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = project / "src" / "pkg" / "rules.py"
    assert main(["--root", str(project), str(module), "test_weak.py"]) == 1
    output = capsys.readouterr().out
    assert "src/pkg/rules.py:11: no test noticed: count + 1 > 2 -> count + 1 >= 2" in output
    assert module.read_text("utf-8") == MODULE


def test_tests_that_fail_without_any_change_are_reported(project: Path) -> None:
    (project / "test_weak.py").write_text("def test_it(): assert False\n", "utf-8")
    with pytest.raises(SystemExit, match="fail without any change"):
        main(["--root", str(project), "src/pkg/rules.py", "test_weak.py"])


def test_a_mistake_that_never_ends_counts_as_noticed(project: Path) -> None:
    module = project / "src" / "pkg" / "rules.py"
    module.write_text("def wait(n):\n    while n > 0:\n        n = n - 1\n    return n\n", "utf-8")
    (project / "test_strong.py").write_text(
        "from pkg.rules import wait\n\n\ndef test_it(): assert wait(2) == 0\n", "utf-8"
    )
    left = survivors(project, module, ["test_strong.py"], patience=2)
    assert "n - 1 -> n + 1" not in {mutant.change for mutant in left}
