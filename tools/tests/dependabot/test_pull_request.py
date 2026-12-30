import subprocess
from pathlib import Path

import pytest

from tools.dependabot.plan import Command, Plan
from tools.dependabot.pull_request import branch_name, describe, labels, title
from tools.tests.dependabot.samples import alert, target

LINK = "https://github.com/octo/demo"


@pytest.mark.parametrize(
    ("ecosystem", "package", "expected"),
    [
        ("pip", "requests", "dependabot/pip/requests"),
        ("npm", "@babel/traverse", "dependabot/npm/-babel-traverse"),
        ("go", "golang.org/x/text", "dependabot/go/golang.org-x-text"),
        ("actions", "actions/checkout", "dependabot/actions/actions-checkout"),
    ],
)
def test_the_branch_names_the_ecosystem_and_the_package(
    ecosystem: str, package: str, expected: str
) -> None:
    assert branch_name(alert(package, ecosystem=ecosystem)) == expected


@pytest.mark.parametrize("package", ["a..b", "yarn.lock", "ends.", "a...b.lock", "@x/y"])
def test_every_branch_name_is_valid_for_git(package: str, tmp_path: Path) -> None:
    name = branch_name(alert(package, ecosystem="npm"))
    subprocess.run(["git", "check-ref-format", f"refs/heads/{name}"], check=True, cwd=tmp_path)
    subprocess.run(["git", "check-ref-format", f"refs/heads/{name}-fix"], check=True, cwd=tmp_path)


def test_the_title_names_the_old_version_when_it_is_known() -> None:
    assert title(target(alert()), Plan("2.28.0")) == "Bump requests from 2.28.0 to 2.32.4"
    assert title(target(alert()), Plan(None)) == "Bump requests to 2.32.4"


def test_labels_start_with_dependencies_and_have_no_repeats() -> None:
    assert labels("") == ("dependencies",)
    assert labels(" security, dependencies ,,security,urgent ") == (
        "dependencies",
        "security",
        "urgent",
    )


def test_the_body_says_what_changed_and_why() -> None:
    body = describe(target(alert()), Plan("2.28.0"), LINK)
    assert body == (
        "Fixes Dependabot alert [#7](https://github.com/octo/demo/security/dependabot/7).\n"
        "\n"
        "**high**: `Requests leaks credentials`\n"
        "\n"
        "Bumps [requests](https://github.com/advisories/GHSA-9hjg-9r4m-mvj7) to `2.32.4` "
        "in `requirements.txt`.\n"
        "\n"
        "---\n"
        "*Created automatically by [auto-fix-alert](https://github.com/octo/demo) workflow.*"
    )


def test_several_alerts_notes_and_commands_are_listed() -> None:
    alerts = (alert(number=3, severity="critical", summary="First"), alert(summary="Second"))
    changes = Plan(
        "1.4",
        commands=(Command(("uv", "lock", "--upgrade-package", "requests==2.32.4"), "backend"),),
        notes=("The range `requests<2` did not allow the patched version.",),
    )
    body = describe(target(*alerts), changes, LINK)
    assert "alerts [#3](" in body
    assert "/3), [#7](" in body
    assert body.index("**critical**: `First`") < body.index("**high**: `Second`")
    assert "The range `requests<2` did not allow the patched version." in body
    assert "`uv lock --upgrade-package requests==2.32.4` in `backend`" in body


@pytest.mark.parametrize(
    "summary",
    ["Fixes #1 and pings @octocat", "`code` and ``more``", "one\n\n# two\n- three", "<img src=x>"],
)
def test_advisory_text_cannot_mention_close_or_format_anything(summary: str) -> None:
    body = describe(target(alert(summary=summary)), Plan(None), LINK)
    line = next(line for line in body.splitlines() if line.startswith("**high**: "))
    code = line.removeprefix("**high**: ")
    fence = code[: len(code) - len(code.lstrip("`"))]
    inner = code[len(fence) : -len(fence)]
    assert code.endswith(fence)
    assert fence not in inner
    assert inner.strip() == " ".join(summary.split())
    assert body.count("\n") == 7
