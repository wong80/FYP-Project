import pytest

from tools.dependabot.ecosystems.uv import plan, workspace_lock
from tools.dependabot.plan import Command, FixError
from tools.tests.dependabot.samples import Tree, alert, planned, skipped, target

REGISTRY = 'source = { registry = "https://pypi.org/simple" }'


def package(name: str, version: str, source: str = REGISTRY, *, wheels: bool = True) -> str:
    files = 'wheels = [{ url = "https://example.com/a.whl", hash = "sha256:0" }]' if wheels else ""
    return f'[[package]]\nname = "{name}"\nversion = "{version}"\n{source}\n{files}\n'


def lock(*packages: str) -> str:
    return 'version = 1\nrevision = 3\nrequires-python = ">=3.12"\n\n' + "\n".join(packages)


def project(*dependencies: str) -> str:
    quoted = ", ".join(f'"{dependency}"' for dependency in dependencies)
    return f'[project]\nname = "x"\nversion = "1"\ndependencies = [{quoted}]\n'


ROOT = package("fyp", "1.0", 'source = { virtual = "." }', wheels=False)
SERVICE = package("forecast", "1.0", 'source = { editable = "service" }', wheels=False)
WORKSPACE = Tree(
    {
        "pyproject.toml": project("ruff>=0.1"),
        "service/pyproject.toml": project("requests>=2.28,<3", "flask"),
        "tools/pyproject.toml": project("requests==2.0"),
        "uv.lock": lock(
            ROOT,
            SERVICE,
            package("requests", "2.31.0"),
            package("urllib3", "1.26.5"),
            package("sdist-only", "1.0", wheels=False),
        ),
    }
)
EXEMPT = (
    "--no-build",
    "--no-binary-package",
    "fyp",
    "--no-binary-package",
    "forecast",
)
UPGRADE = ("uv", "lock", *EXEMPT, "--upgrade-package")


def test_a_direct_dependency_is_raised_in_the_member_that_declares_it() -> None:
    outcome = planned(plan(target(alert(manifest="uv.lock")), WORKSPACE))
    assert outcome.edits == {
        "service/pyproject.toml": WORKSPACE["service/pyproject.toml"].replace("2.28", "2.32.4")
    }
    assert outcome.commands == (Command((*UPGRADE, "requests==2.32.4"), "."),)
    assert outcome.generated == ("uv.lock",)
    assert outcome.before == "2.31.0"


def test_a_transitive_dependency_needs_only_the_lock_file() -> None:
    urllib3 = alert("urllib3", "2.2.2", manifest="uv.lock", relationship="transitive")
    outcome = planned(plan(target(urllib3), WORKSPACE))
    assert outcome.edits == {}
    assert outcome.commands == (Command((*UPGRADE, "urllib3==2.2.2"), "."),)
    assert outcome.before == "1.26.5"


def declaring(version: str) -> Tree:
    metadata = f'[[manifest.dependency-metadata]]\nname = "sdist-only"\nversion = "{version}"\n\n'
    start = WORKSPACE["uv.lock"].index("[[package]]")
    text = WORKSPACE["uv.lock"]
    return Tree(WORKSPACE | {"uv.lock": text[:start] + metadata + text[start:]})


@pytest.mark.parametrize(
    ("declared", "exemption"),
    [
        ("1.0", ("--no-binary-package", "sdist-only", "--upgrade-package", "sdist-only==1.0")),
        ("1.1", ()),
    ],
)
def test_a_package_without_a_wheel_must_say_what_it_needs_and_keeps_its_version(
    declared: str, exemption: tuple[str, ...]
) -> None:
    urllib3 = target(alert("urllib3", "2.2.2", manifest="uv.lock"))
    argv = planned(plan(urllib3, declaring(declared))).commands[0].argv
    upgrade = ("--upgrade-package", "urllib3==2.2.2")
    assert argv == ("uv", "lock", *EXEMPT, *exemption, *upgrade)


def test_a_vulnerable_package_without_a_wheel_is_not_held_at_its_old_version() -> None:
    itself = target(alert("sdist-only", "1.1", manifest="uv.lock", vulnerable="< 1.1"))
    argv = planned(plan(itself, declaring("1.0"))).commands[0].argv
    assert argv == (*UPGRADE, "sdist-only==1.1")


def test_a_workspace_below_the_repository_root_is_locked_where_it_lives() -> None:
    tree = Tree({f"backend/{path}": text for path, text in WORKSPACE.items()})
    outcome = planned(plan(target(alert(manifest="backend/uv.lock")), tree))
    assert set(outcome.edits) == {"backend/service/pyproject.toml"}
    assert outcome.commands[0].directory == "backend"
    assert outcome.generated == ("backend/uv.lock",)


def test_the_root_settings_and_constraints_files_of_the_members_follow() -> None:
    tree = Tree(
        WORKSPACE
        | {
            "pyproject.toml": '[tool.uv]\nconstraint-dependencies = ["Requests<2.32"]\n',
            "service/constraints.txt": "requests==2.31.0\n",
            "uv.lock": lock(SERVICE, package("requests", "2.31.0")),
        }
    )
    outcome = planned(plan(target(alert(manifest="uv.lock")), tree))
    assert outcome.edits["pyproject.toml"].endswith('["Requests>=2.32.4,<2.33"]\n')
    assert outcome.edits["service/constraints.txt"] == "requests==2.32.4\n"
    assert len(outcome.notes) == 1


@pytest.mark.parametrize("locked", ["2.32.4", "2.34.2"])
def test_a_locked_version_is_never_lowered(locked: str) -> None:
    tree = Tree(WORKSPACE | {"uv.lock": lock(ROOT, SERVICE, package("requests", locked))})
    outcome = skipped(plan(target(alert(manifest="uv.lock")), tree))
    assert outcome.fixed


def test_a_locked_version_outside_the_vulnerable_range_is_left_alone() -> None:
    late = alert(patched="2.32.4", vulnerable=">= 2.32.0, < 2.32.4", manifest="uv.lock")
    assert skipped(plan(target(late), WORKSPACE)).fixed


def test_a_newer_copy_for_another_python_is_not_lowered_with_the_old_one() -> None:
    copies = lock(ROOT, package("numpy", "2.0.0"), package("numpy", "1.26.0"))
    numpy = alert("numpy", "1.26.4", manifest="uv.lock", vulnerable="< 1.26.4")
    outcome = planned(plan(target(numpy), Tree({"uv.lock": copies})))
    assert outcome.before == "1.26.0"
    assert outcome.commands[0].argv[-1] == "numpy>=1.26.4"


def test_two_vulnerable_copies_each_get_the_fix_of_their_own_release_line() -> None:
    copies = lock(ROOT, package("numpy", "2.0.0"), package("numpy", "1.26.0"))
    first = alert("numpy", "1.26.4", manifest="uv.lock", number=1)
    second = alert("numpy", "2.0.2", manifest="uv.lock", number=2, vulnerable=">= 2.0.0, < 2.0.2")
    outcome = planned(plan(target(first, second), Tree({"uv.lock": copies})))
    assert outcome.before == "1.26.0"
    assert outcome.commands[0].argv[-1] == "numpy>=1.26.4"


def test_a_package_that_is_not_locked_needs_nothing() -> None:
    outcome = skipped(plan(target(alert("django", "5.0.1", manifest="uv.lock")), WORKSPACE))
    assert outcome.fixed
    assert "django" in outcome.reason
    assert "does not exist" in skipped(plan(target(alert(manifest="uv.lock")), Tree())).reason


def test_a_minimum_reported_in_a_pyproject_is_raised_even_when_the_lock_is_fine() -> None:
    tree = Tree(WORKSPACE | {"uv.lock": lock(ROOT, SERVICE, package("requests", "2.34.2"))})
    declared = target(alert(manifest="service/pyproject.toml"), manifest="uv.lock")
    outcome = planned(plan(declared, tree))
    assert set(outcome.edits) == {"service/pyproject.toml"}
    assert outcome.before == "2.28"
    assert outcome.commands[0].argv == ("uv", "lock", *EXEMPT)


def test_projects_outside_the_repository_are_not_touched() -> None:
    outside = package("shared", "1.0", 'source = { editable = "../shared" }', wheels=False)
    tree = Tree({"uv.lock": lock(outside, package("requests", "2.31.0"))})
    assert planned(plan(target(alert(manifest="uv.lock")), tree)).edits == {}


def test_a_lock_file_that_cannot_be_parsed_is_an_error() -> None:
    with pytest.raises(FixError, match=r"uv\.lock"):
        plan(target(alert(manifest="uv.lock")), Tree({"uv.lock": "[[package"}))


@pytest.mark.parametrize(
    ("manifest", "expected"),
    [
        ("pyproject.toml", "uv.lock"),
        ("service/pyproject.toml", "uv.lock"),
        ("tools/pyproject.toml", "tools/pyproject.toml"),
        ("uv.lock", "uv.lock"),
        ("requirements.txt", "requirements.txt"),
    ],
)
def test_a_pyproject_belongs_to_the_lock_file_that_lists_it(manifest: str, expected: str) -> None:
    assert workspace_lock(manifest, WORKSPACE) == expected
