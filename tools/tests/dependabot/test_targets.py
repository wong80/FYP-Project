import pytest

from tools.dependabot.plan import FixError
from tools.dependabot.targets import group, plan
from tools.tests.dependabot.samples import Tree, alert, planned, skipped, target

LOCK = """\
version = 1

[[package]]
name = "forecast"
version = "1.0"
source = { editable = "service" }

[[package]]
name = "requests"
version = "2.31.0"
source = { registry = "https://pypi.org/simple" }
wheels = [{ url = "https://example.com/a.whl" }]
"""
MALFORMED = {
    "uv.lock": (
        "[[",
        'package = "x"\n',
        '[[package]]\nversion = "1.0"\n',
        '[[package]]\nname = "requests"\nversion = "1.0"\nsource = 1\n',
    ),
    "package-lock.json": (
        "{",
        '{"packages": ["requests"]}',
        '{"packages": {"node_modules/requests": null}}',
        "[" * 100_000,
    ),
}
UV = Tree({"uv.lock": LOCK, "service/pyproject.toml": '[project]\ndependencies = ["requests"]\n'})


def test_alerts_for_one_package_and_manifest_become_one_fix_for_the_highest_version() -> None:
    first, second = alert(patched="2.9.2", number=9), alert(patched="2.10.0", number=3)
    grouped = group([first, second], Tree())
    assert grouped == (target(second, first),)
    assert str(grouped[0].patched) == "2.10.0"


@pytest.mark.parametrize(
    ("ecosystem", "lower", "higher"),
    [("pip", "2.0rc1", "2.0.post1"), ("npm", "2.0.0-alpha.1", "2.0.0-alpha.beta")],
)
def test_each_ecosystem_compares_versions_by_its_own_rules(
    ecosystem: str, lower: str, higher: str
) -> None:
    alerts = [alert(patched=patched, ecosystem=ecosystem) for patched in (higher, lower)]
    assert str(target(*alerts).patched) == higher


def test_names_that_mean_the_same_package_are_grouped() -> None:
    pip = [alert("Foo_Bar", number=1), alert("foo.bar", number=2)]
    npm = [alert("foo_bar", ecosystem="npm", number=3), alert("foo-bar", ecosystem="npm", number=4)]
    assert [len(found.alerts) for found in group(pip, Tree())] == [2]
    assert [len(found.alerts) for found in group(npm, Tree())] == [1, 1]


def test_each_manifest_gets_its_own_fix() -> None:
    alerts = [alert(manifest="a/requirements.txt"), alert(manifest="b/requirements.txt", number=8)]
    assert [found.manifest for found in group(alerts, Tree())] == [
        "a/requirements.txt",
        "b/requirements.txt",
    ]


def test_a_workspace_member_and_its_lock_file_become_one_fix() -> None:
    alerts = [alert(manifest="service/pyproject.toml", number=1), alert(manifest="uv.lock")]
    grouped = group(alerts, UV)
    assert [(found.manifest, len(found.alerts)) for found in grouped] == [("uv.lock", 2)]


@pytest.mark.parametrize("lock", MALFORMED["uv.lock"])
def test_a_malformed_lock_file_does_not_stop_the_other_alerts(lock: str) -> None:
    tree = Tree({"uv.lock": lock, "requirements.txt": "flask==1.0\n"})
    alerts = [alert(manifest="pyproject.toml"), alert("flask", "1.1", number=8)]
    manifests = [found.manifest for found in group(alerts, tree)]
    assert manifests == ["pyproject.toml", "requirements.txt"]


@pytest.mark.parametrize(
    ("path", "lock"), [(path, lock) for path, locks in MALFORMED.items() for lock in locks]
)
def test_a_malformed_lock_file_is_an_error_that_names_the_file(path: str, lock: str) -> None:
    ecosystem = "pip" if path == "uv.lock" else "npm"
    tree = Tree({path: lock, "package.json": "{}", "pyproject.toml": ""})
    with pytest.raises(FixError, match=path):
        plan(target(alert(ecosystem=ecosystem, manifest=path)), tree)


def test_the_most_severe_fix_comes_first() -> None:
    alerts = [
        alert("a", severity="low", number=1),
        alert("b", severity="high", number=2),
        alert("c", severity="critical", number=4),
        alert("d", severity="critical", number=3),
    ]
    assert [found.package for found in group(alerts, Tree())] == ["d", "c", "b", "a"]


def test_every_ecosystem_reaches_its_planner() -> None:
    tree = Tree(
        UV
        | {
            "requirements.txt": "requests==2.0\n",
            "package.json": '{"dependencies": {"requests": "2.0.0"}}',
            "go.mod": "require octo/demo v1.0.0\n",
            "app.csproj": '<PackageReference Include="requests" Version="2.0.0" />',
            "ci.yml": "- uses: octo/demo@v1.0.0\n",
        }
    )
    for ecosystem, package, manifest in (
        ("pip", "requests", "requirements.txt"),
        ("pip", "requests", "uv.lock"),
        ("npm", "requests", "package.json"),
        ("go", "octo/demo", "go.mod"),
        ("nuget", "requests", "app.csproj"),
        ("actions", "octo/demo", "ci.yml"),
    ):
        found = alert(package, ecosystem=ecosystem, manifest=manifest)
        assert planned(plan(target(found), tree)).before is not None, manifest


def test_an_unsupported_ecosystem_is_skipped_by_name() -> None:
    found = alert("com.example:demo", ecosystem="maven", manifest="pom.xml")
    assert "maven" in skipped(plan(target(found), Tree())).reason
