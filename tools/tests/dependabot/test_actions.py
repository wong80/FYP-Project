import pytest

from tools.dependabot.ecosystems.actions import plan, raise_reference
from tools.dependabot.plan import Alert, FixError
from tools.dependabot.versions import parse_semantic
from tools.tests.dependabot.samples import Tree, alert, planned, skipped, target

WORKFLOW = """\
jobs:
  build:
    steps:
      - uses: actions/checkout@v3
      - name: again
        uses: "Actions/Checkout@v3.5.0"  # the same action
      - uses: actions/checkout-extra@v3
      - uses: actions/cache/restore@v3
      - run: |
          echo "uses: actions/checkout@v3"
      - uses: actions/checkout@8e5e7e5ab8b370d6c329ec480221332ada57f0ab # v3.5.2
      - uses: ./actions/checkout@v3
"""
PATH = ".github/workflows/build.yml"


def action(package: str = "actions/checkout", patched: str = "4.1.7") -> Alert:
    return alert(package, patched, ecosystem="actions", manifest=PATH, relationship="unknown")


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("v3", "v4"),
        ("v3.5", "v4.1"),
        ("v3.5.0", "v4.1.7"),
        ("3.5.0", "4.1.7"),
        ("v4.0.0-beta.1", "v4.1.7"),
        ("v4.1.6", "v4.1.7"),
        ("v4", "v4"),
        ("v4.1", "v4.1"),
        ("v4.2.0", "v4.2.0"),
        ("v5", "v5"),
    ],
)
def test_a_reference_keeps_its_precision_and_never_goes_back(written: str, expected: str) -> None:
    assert raise_reference(written, parse_semantic("4.1.7")).text == expected


def test_every_use_of_the_action_is_raised_and_commit_pins_stay() -> None:
    outcome = planned(plan(target(action()), Tree({PATH: WORKFLOW})))
    assert outcome.edits == {
        PATH: WORKFLOW.replace(
            "- uses: actions/checkout@v3\n", "- uses: actions/checkout@v4\n", 1
        ).replace("Actions/Checkout@v3.5.0", "Actions/Checkout@v4.1.7")
    }
    assert (outcome.before, outcome.commands) == ("3", ())


def test_an_action_inside_a_repository_is_found_by_the_repository_name() -> None:
    outcome = planned(plan(target(action("actions/cache", "4.2.0")), Tree({PATH: WORKFLOW})))
    assert outcome.edits == {PATH: WORKFLOW.replace("cache/restore@v3", "cache/restore@v4")}


def test_a_moving_tag_of_the_patched_release_is_already_fixed() -> None:
    tree = Tree({PATH: "- uses: actions/checkout@v4\n"})
    assert skipped(plan(target(action()), tree)).fixed


@pytest.mark.parametrize("reference", ["main", "8e5e7e5ab8b370d6c329ec480221332ada57f0ab"])
def test_branches_and_commits_are_never_replaced_by_a_tag(reference: str) -> None:
    tree = Tree({PATH: f"- uses: actions/checkout@{reference}\n"})
    assert not skipped(plan(target(action()), tree)).fixed


def test_a_file_that_is_not_a_workflow_is_skipped() -> None:
    found = alert("actions/checkout", "4.1.7", ecosystem="actions", manifest="Dockerfile")
    assert "not a workflow" in skipped(plan(target(found), Tree({"Dockerfile": ""}))).reason


def test_a_missing_workflow_is_skipped() -> None:
    assert "does not exist" in skipped(plan(target(action()), Tree())).reason
    with pytest.raises(FixError):
        raise_reference("main", parse_semantic("4.1.7"))
