import json
from typing import Any

import pytest

from tools.dependabot.ecosystems.npm import plan, project_lock, raise_range
from tools.dependabot.plan import Alert, Command, FixError
from tools.dependabot.versions import parse_semantic
from tools.tests.dependabot.samples import Tree, after, alert, planned, skipped, target


@pytest.mark.parametrize(
    ("written", "patched", "expected"),
    [
        ("1.2.5", "1.2.6", "1.2.6"),
        ("=1.2.5", "1.2.6", "=1.2.6"),
        ("^1.2.5", "1.2.6", "^1.2.6"),
        ("~1.2.5", "1.2.6", "~1.2.6"),
        (">=1.2.5", "1.2.6", ">=1.2.6"),
        (">1.2.5", "1.2.6", ">=1.2.6"),
        (">=1.2.5 <2.0.0", "1.2.6", ">=1.2.6 <2.0.0"),
        (">= 1.2.5 < 2", "1.2.6", ">= 1.2.6 < 2"),
        ("<2.0.0", "1.2.6", ">=1.2.6 <2.0.0"),
        ("<=2.5.0", "2.4.9", ">=2.4.9 <=2.5.0"),
        ("<=2.5.0", "2.5.0", ">=2.5.0 <=2.5.0"),
        ("<=2.5", "2.5.9", ">=2.5.9 <=2.5"),
        ("1.x", "1.2.6", "^1.2.6"),
        ("1", "1.2.6", "^1.2.6"),
        ("~1", "1.2.6", "^1.2.6"),
        ("1.2.x", "1.2.6", "~1.2.6"),
        ("1.2", "1.2.6", "~1.2.6"),
        ("^0.2.3", "0.2.7", "^0.2.7"),
        ("0.x", "0.5.2", ">=0.5.2 <1.0.0"),
        ("*", "1.2.6", ">=1.2.6"),
        ("", "1.2.6", ">=1.2.6"),
        ("^1.2.5 || ^2.0.0", "1.2.6", "^1.2.6 || ^2.0.0"),
        ("^1.0.0 || ^2.0.0", "2.0.5", "^2.0.5"),
    ],
)
def test_the_minimum_rises_and_the_operator_stays(
    written: str, patched: str, expected: str
) -> None:
    raised = raise_range(written, parse_semantic(patched))
    assert (raised.text, raised.lifted) == (expected, False)


@pytest.mark.parametrize(
    ("written", "patched", "expected"),
    [
        ("^1.2.5", "2.0.1", "^2.0.1"),
        ("~1.2.5", "1.3.2", "~1.3.2"),
        ("^0.2.3", "0.3.1", "^0.3.1"),
        ("1.2.x", "1.3.2", "~1.3.2"),
        ("1.x", "2.0.1", "^2.0.1"),
        (">=1.2.5 <2.0.0", "2.1.0", ">=2.1.0 <3.0.0"),
        ("<=1.9.9", "2.1.0", ">=2.1.0 <=2.1.0"),
        ("<=2.5.0", "2.5.1", ">=2.5.1 <=2.5.1"),
        ("<2.5.0", "2.5.0", ">=2.5.0 <2.6.0"),
        ("^1.0.0 || ^2.0.0", "3.1.0", "^3.1.0"),
    ],
)
def test_a_range_that_excludes_the_patched_version_moves(
    written: str, patched: str, expected: str
) -> None:
    raised = raise_range(written, parse_semantic(patched))
    assert (raised.text, raised.lifted) == (expected, True)


@pytest.mark.parametrize("written", ["1.2.6", "1.10.0", "^1.2.6", ">=2", "2.x", "~1.3 || 2"])
def test_a_range_without_older_versions_stays(written: str) -> None:
    raised = raise_range(written, parse_semantic("1.2.6"))
    assert (raised.text, raised.changed) == (written, False)


@pytest.mark.parametrize(
    "written",
    [
        "latest",
        "file:../minimist",
        "workspace:*",
        "npm:other@^1.0.0",
        "git+https://example.com/minimist.git",
        "minimistjs/minimist",
        "https://example.com/minimist.tgz",
        "1.0.0 - 2.0.0",
        "$minimist",
    ],
)
def test_anything_that_is_not_a_plain_range_is_an_error(written: str) -> None:
    with pytest.raises(FixError, match="range"):
        raise_range(written, parse_semantic("1.2.6"))


MANIFEST = """{
\t"name": "minimist",
\t"minimist": "1.2.5",
\t"scripts": {"minimist": "1.2.5"},
\t"dependencies": { "minimist":"^1.2.5",
\t\t"@types/minimist" : "^1.2.5", "mkdirp": "0.5.5" },
\t"devDependencies": {
\t\t"minimist": "~1.2.0"
\t},
\t"config": {"dependencies": {"minimist": "1.2.5"}}
}"""


def minimist(manifest: str = "package.json", **changes: Any) -> Alert:
    fields: dict[str, Any] = {"package": "minimist", "patched": "1.2.6", "ecosystem": "npm"}
    fields |= {"manifest": manifest} | changes
    return alert(**fields)


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_only_the_versions_change_and_the_formatting_stays(ending: str) -> None:
    text = MANIFEST.replace("\n", ending)
    tree = Tree({"package.json": text})
    outcome = planned(plan(target(minimist()), tree))
    assert outcome.edits == {
        "package.json": text.replace('"minimist":"^1.2.5"', '"minimist":"^1.2.6"').replace(
            "~1.2.0", "~1.2.6"
        )
    }
    assert (outcome.before, outcome.commands, outcome.generated) == ("1.2.5", (), ())


@pytest.mark.parametrize("section", ["peerDependencies", "optionalDependencies"])
def test_every_kind_of_dependency_is_raised(section: str) -> None:
    tree = Tree({"web/package.json": json.dumps({section: {"@scope/pkg": "1.0.0"}})})
    scoped = minimist("web/package.json", package="@scope/pkg")
    assert json.loads(after(plan(target(scoped), tree), tree)["web/package.json"]) == {
        section: {"@scope/pkg": "1.2.6"}
    }


def test_a_moved_range_is_explained_and_an_unusual_one_names_the_file() -> None:
    tree = Tree({"package.json": '{"dependencies": {"minimist": "^0.0.8"}}'})
    assert "`^0.0.8`" in planned(plan(target(minimist()), tree)).notes[0]
    broken = Tree({"package.json": '{"dependencies": {"minimist": "latest"}}'})
    with pytest.raises(FixError, match=r"package\.json"):
        plan(target(minimist()), broken)
    with pytest.raises(FixError, match=r"package\.json"):
        plan(target(minimist()), Tree({"package.json": "{"}))


def lock(packages: dict[str, dict[str, object]], version: int = 3) -> str:
    return json.dumps({"lockfileVersion": version, "packages": {"": {}} | packages})


def update(package: str = "minimist", version: int = 3) -> tuple[str, ...]:
    return (
        "npm",
        "update",
        package,
        "--package-lock-only",
        "--ignore-scripts",
        "--no-audit",
        "--no-fund",
        f"--lockfile-version={version}",
    )


DIRECT = Tree(
    {
        "web/package.json": '{"dependencies": {"minimist": "1.2.5"}}',
        "web/package-lock.json": lock({"node_modules/minimist": {"version": "1.2.5"}}),
    }
)


def test_a_locked_direct_dependency_changes_the_manifest_and_the_lock() -> None:
    found = minimist("web/package-lock.json")
    outcome = planned(plan(target(found), DIRECT))
    assert outcome.edits == {"web/package.json": '{"dependencies": {"minimist": "1.2.6"}}'}
    assert outcome.commands == (Command(update(), "web"),)
    assert outcome.generated == ("web/package-lock.json",)
    assert outcome.before == "1.2.5"


def test_a_transitive_dependency_needs_only_the_lock_file() -> None:
    packages: dict[str, dict[str, object]] = {
        "node_modules/minimist": {"version": "1.2.8"},
        "node_modules/mkdirp/node_modules/minimist": {"version": "0.0.8"},
        "node_modules/not-minimist": {"version": "0.0.1"},
    }
    tree = Tree({"package.json": "{}", "package-lock.json": lock(packages, 2)})
    old = minimist("package-lock.json", patched="0.2.1", vulnerable="< 0.2.1")
    outcome = planned(plan(target(old), tree))
    assert (outcome.edits, outcome.before) == ({}, "0.0.8")
    assert outcome.commands == (Command(update(version=2), "."),)
    new = minimist("package-lock.json", vulnerable=">= 1.0.0, < 1.2.6", relationship="transitive")
    assert skipped(plan(target(new), tree)).fixed


def test_an_alias_is_found_by_the_name_of_the_real_package() -> None:
    packages: dict[str, dict[str, object]] = {
        "node_modules/args": {"name": "minimist", "version": "1.2.5"},
        "node_modules/minimist": {"name": "other", "version": "1.0.0"},
    }
    tree = Tree({"package-lock.json": lock(packages)})
    assert planned(plan(target(minimist("package-lock.json")), tree)).before == "1.2.5"


def test_the_first_lock_file_format_is_understood_and_kept() -> None:
    nested = {"version": "0.5.5", "dependencies": {"minimist": {"version": "1.2.5"}}}
    text = json.dumps({"lockfileVersion": 1, "dependencies": {"mkdirp": nested}})
    tree = Tree({"package.json": "{}", "package-lock.json": text})
    outcome = planned(plan(target(minimist("package-lock.json")), tree))
    assert outcome.commands == (Command(update(version=1), "."),)
    git = {"minimist": {"version": "git+ssh://git@example.com/minimist.git#0123"}}
    tree = Tree({"package-lock.json": json.dumps({"lockfileVersion": 1, "dependencies": git})})
    assert skipped(plan(target(minimist("package-lock.json")), tree)).fixed


WORKSPACE = Tree(
    {
        "package.json": '{"workspaces": ["packages/*"]}',
        "packages/a/package.json": '{"dependencies": {"minimist": "1.2.5"}}',
        "package-lock.json": lock(
            {
                "packages/a": {"version": "1.0.0"},
                "node_modules/a": {"resolved": "packages/a", "link": True},
                "node_modules/minimist": {"version": "1.2.5"},
            }
        ),
        "other/package.json": '{"dependencies": {"minimist": "1.2.5"}}',
    }
)


def test_a_workspace_member_is_edited_and_locked_at_the_root() -> None:
    found = target(minimist("packages/a/package.json"), manifest="package-lock.json")
    outcome = planned(plan(found, WORKSPACE))
    assert set(outcome.edits) == {"packages/a/package.json"}
    assert outcome.commands == (Command(update(), "."),)


@pytest.mark.parametrize(
    ("manifest", "expected"),
    [
        ("package.json", "package-lock.json"),
        ("packages/a/package.json", "package-lock.json"),
        ("other/package.json", "other/package.json"),
        ("package-lock.json", "package-lock.json"),
        ("yarn.lock", "yarn.lock"),
    ],
)
def test_a_manifest_belongs_to_the_lock_file_that_lists_it(manifest: str, expected: str) -> None:
    assert project_lock(manifest, WORKSPACE) == expected


def test_a_published_lock_file_wins_the_way_it_does_in_npm() -> None:
    tree = Tree(WORKSPACE | {"npm-shrinkwrap.json": WORKSPACE["package-lock.json"]})
    assert project_lock("package.json", tree) == "npm-shrinkwrap.json"


@pytest.mark.parametrize("other", ["yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb"])
def test_projects_locked_by_another_tool_are_left_alone(other: str) -> None:
    tree = Tree({"package.json": '{"dependencies": {"minimist": "1.2.5"}}', other: ""})
    for manifest in ("package.json", other):
        assert other in skipped(plan(target(minimist(manifest)), tree)).reason


@pytest.mark.parametrize(
    ("tree", "fixed"),
    [
        (Tree({"package.json": '{"dependencies": {"minimist": "^1.2.6"}}'}), True),
        (Tree({"package.json": '{"dependencies": {"mkdirp": "1.0.0"}}'}), False),
        (Tree(), False),
    ],
)
def test_nothing_to_do_is_a_skip_with_a_reason(tree: Tree, fixed: bool) -> None:
    assert skipped(plan(target(minimist()), tree)).fixed == fixed


def test_a_fixed_lock_file_needs_a_change_only_if_the_manifest_was_reported() -> None:
    manifest = '{"dependencies": {"minimist": "^1.2.0"}}'
    fixed = lock({"node_modules/minimist": {"version": "1.2.6"}})
    tree = Tree({"package.json": manifest, "package-lock.json": fixed})
    assert skipped(plan(target(minimist("package-lock.json")), tree)).fixed
    reported = target(minimist("package.json"), manifest="package-lock.json")
    assert planned(plan(reported, tree)).edits == {"package.json": manifest.replace("0", "6")}


def test_a_missing_lock_file_is_skipped() -> None:
    outcome = skipped(plan(target(minimist("package-lock.json")), Tree()))
    assert "does not exist" in outcome.reason


def test_a_package_that_is_not_locked_needs_nothing() -> None:
    absent = minimist("web/package-lock.json", package="left-pad")
    outcome = skipped(plan(target(absent), DIRECT))
    assert outcome.fixed
    assert "left-pad" in outcome.reason
