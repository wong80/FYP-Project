import pytest

from tools.dependabot.ecosystems.go import plan
from tools.dependabot.plan import Alert, Command, FixError
from tools.tests.dependabot.samples import Tree, alert, planned, skipped, target

MODULE = """\
module example.com/app

go 1.23

require (
\tgolang.org/x/text v0.3.7
\tgolang.org/x/text/extra v0.1.0
\tgolang.org/x/net v0.17.0 // indirect
\tgolang.org/x/sys v0.0.0-20220314234659-1baeb1ce4c0b // pinned for the build
)

require github.com/old/api v2.0.0+incompatible

exclude (
\tgolang.org/x/tools v0.1.0
)

replace (
\tgithub.com/forked/lib => ./lib
)

require github.com/forked/lib v1.0.0
"""
TREE = Tree({"api/go.mod": MODULE})


def module(package: str, patched: str) -> Alert:
    return alert(package, patched, ecosystem="go", manifest="api/go.mod", relationship="unknown")


@pytest.mark.parametrize(
    ("package", "patched", "before"),
    [
        ("golang.org/x/text", "0.3.8", "0.3.7"),
        ("golang.org/x/sys", "0.1.0", "0.0.0-20220314234659-1baeb1ce4c0b"),
        ("github.com/old/api", "2.0.1", "2.0.0+incompatible"),
    ],
)
def test_a_required_module_is_raised_in_its_own_directory(
    package: str, patched: str, before: str
) -> None:
    outcome = planned(plan(target(module(package, patched)), TREE))
    assert outcome.commands == (
        Command(("go", "get", f"{package}@v{patched}"), "api"),
        Command(("go", "mod", "tidy"), "api"),
    )
    assert outcome.generated == ("api/go.mod", "api/go.sum")
    assert (outcome.before, outcome.edits) == (before, {})


@pytest.mark.parametrize("patched", ["0.3.7", "0.3.5"])
def test_a_newer_module_is_never_lowered(patched: str) -> None:
    assert skipped(plan(target(module("golang.org/x/text", patched)), TREE)).fixed


@pytest.mark.parametrize("package", ["golang.org/x/net", "golang.org/x/tools", "golang.org/x"])
def test_only_modules_the_project_requires_directly_are_raised(package: str) -> None:
    outcome = skipped(plan(target(module(package, "9.0.0")), TREE))
    assert not outcome.fixed
    assert "transitive" in outcome.reason


def test_vendored_modules_are_copied_again() -> None:
    tree = Tree(TREE | {"api/vendor/modules.txt": "## explicit\n"})
    outcome = planned(plan(target(module("golang.org/x/text", "0.3.8")), tree))
    assert outcome.commands[-1] == Command(("go", "mod", "vendor"), "api")
    assert outcome.generated[-1] == "api/vendor"


def test_a_replaced_module_needs_a_person() -> None:
    with pytest.raises(FixError, match="replace"):
        plan(target(module("github.com/forked/lib", "1.0.1")), TREE)


def test_other_files_and_missing_files_are_skipped() -> None:
    found = alert("golang.org/x/text", "0.3.8", ecosystem="go", manifest="go.sum")
    assert "go.sum" in skipped(plan(target(found), Tree({"go.sum": ""}))).reason
    absent = skipped(plan(target(module("golang.org/x/text", "0.3.8")), Tree()))
    assert "does not exist" in absent.reason
