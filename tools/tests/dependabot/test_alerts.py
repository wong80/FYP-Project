import pytest

from tools.dependabot.alerts import parse_severities, select
from tools.dependabot.plan import Alert, FixError
from tools.tests.dependabot.samples import alert, payload

HIGH = parse_severities("critical,high")


def eligible(*payloads: dict[str, object]) -> tuple[Alert, ...]:
    return select(payloads, HIGH).eligible


def test_the_fields_of_the_api_response_are_read() -> None:
    assert eligible(payload()) == (alert(),)


@pytest.mark.parametrize(
    ("severity", "chosen"), [("critical", True), ("high", True), ("medium", False), ("low", False)]
)
def test_only_the_wanted_severities_are_chosen(severity: str, chosen: bool) -> None:
    selection = select([payload(severity=severity)], HIGH)
    assert bool(selection.eligible) == chosen
    assert selection.ignored == (() if chosen else ("severity",))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("critical,high", {"critical", "high"}),
        (" Critical , LOW ,", {"critical", "low"}),
        ("medium", {"medium"}),
    ],
)
def test_the_severity_filter_forgives_case_and_spaces(text: str, expected: set[str]) -> None:
    assert parse_severities(text) == expected


@pytest.mark.parametrize("text", ["hihg", "critical,moderate", "", " , "])
def test_a_severity_filter_that_would_silently_match_nothing_is_an_error(text: str) -> None:
    with pytest.raises(FixError, match="critical, high, medium, low"):
        parse_severities(text)


def test_an_alert_without_a_patched_version_is_ignored() -> None:
    selection = select([payload(patched=None)], HIGH)
    assert (selection.eligible, selection.ignored) == ((), ("no patched version",))


@pytest.mark.parametrize(
    ("manifest", "chosen"),
    [
        ("requirements.txt", False),
        ("pyproject.toml", False),
        ("poetry.lock", False),
        ("uv.lock", True),
        ("web/package-lock.json", True),
        ("npm-shrinkwrap.json", True),
    ],
)
def test_transitive_packages_are_fixed_only_where_a_lock_file_can_be_updated(
    manifest: str, chosen: bool
) -> None:
    selection = select([payload(manifest=manifest, relationship="transitive")], HIGH)
    assert bool(selection.eligible) == chosen
    assert selection.ignored == (() if chosen else ("transitive",))


@pytest.mark.parametrize("relationship", ["direct", "unknown", "inconclusive", None])
def test_an_unknown_relationship_is_left_to_the_manifest(relationship: str | None) -> None:
    assert len(eligible(payload(relationship=relationship))) == 1


@pytest.mark.parametrize(
    ("ecosystem", "package"),
    [
        ("pip", "requests; touch pwned"),
        ("pip", "--index-url=https://example.com"),
        ("pip", "requests==1.0"),
        ("pip", "requests\nflask"),
        ("pip", ""),
        ("npm", "minimist@1.0.0"),
        ("npm", "--registry=https://example.com"),
        ("npm", "-g"),
        ("npm", "@scope"),
        ("npm", "../../minimist"),
        ("go", "golang.org/x/text@v0.0.1"),
        ("go", "-u"),
        ("go", "./..."),
        ("go", "golang.org/x/..."),
        ("nuget", "$(id)"),
        ("nuget", "Newtonsoft.Json --source x"),
        ("actions", "checkout"),
        ("actions", "actions/checkout@v1"),
        ("actions", "-x/checkout"),
        ("pip", "a" * 300),
    ],
)
def test_a_hostile_package_name_is_refused_and_the_rest_goes_on(
    ecosystem: str, package: str
) -> None:
    hostile = payload(package, "2.0.0", ecosystem=ecosystem, number=1)
    selection = select([hostile, payload(number=2)], HIGH)
    assert [chosen.number for chosen in selection.eligible] == [2]
    assert [number for number, _ in selection.refused] == [1]
    assert "package name" in selection.refused[0][1]


@pytest.mark.parametrize("ecosystem", ["pip", "npm", "go", "nuget", "actions"])
@pytest.mark.parametrize(
    "patched",
    ["2.0.0 && id", "--pre", "latest", "2.0.0\n", ">=1", "$(id)", "1.0/../x", "1" * 300],
)
def test_a_hostile_version_is_refused(ecosystem: str, patched: str) -> None:
    hostile = payload("octo/demo" if ecosystem == "actions" else "demo", patched)
    hostile["dependency"]["package"]["ecosystem"] = ecosystem
    selection = select([hostile], HIGH)
    assert selection.eligible == ()
    assert "version" in selection.refused[0][1]


@pytest.mark.parametrize(
    "manifest",
    [
        "/etc/passwd",
        "../requirements.txt",
        "a/../../b.txt",
        "-r.txt",
        "a/-x.csproj",
        "a\nb.txt",
        "",
    ],
)
def test_a_manifest_path_outside_the_repository_is_refused(manifest: str) -> None:
    selection = select([payload(manifest=manifest)], HIGH)
    assert selection.eligible == ()
    assert "path" in selection.refused[0][1]


def test_an_advisory_identifier_that_could_forge_a_link_is_refused() -> None:
    selection = select([payload(advisory="GHSA-x) [click](https://example.com")], HIGH)
    assert "advisory" in selection.refused[0][1]


def test_a_payload_with_missing_fields_is_refused_and_the_rest_goes_on() -> None:
    selection = select([{"number": 3}, {}, payload(number=4)], HIGH)
    assert [chosen.number for chosen in selection.eligible] == [4]
    assert [number for number, _ in selection.refused] == [3, 0]


def test_real_names_of_every_ecosystem_are_accepted() -> None:
    names = {
        "pip": ["ruamel.yaml", "Django", "zope.interface", "a"],
        "npm": ["@babel/traverse", "JSONStream", "lodash.template", "@types/node", "~tilde"],
        "go": ["golang.org/x/text", "gopkg.in/yaml.v2", "github.com/foo/bar/v2", "k8s.io/api"],
        "nuget": ["Newtonsoft.Json", "log4net", "System.Text.Encodings.Web"],
        "actions": ["actions/checkout", "tj-actions/changed-files", "some_org/repo.name"],
    }
    for ecosystem, packages in names.items():
        for package in packages:
            assert eligible(payload(package, "1.2.3", ecosystem=ecosystem)), package


@pytest.mark.parametrize(("alias", "name"), [("gomod", "go"), ("github_actions", "actions")])
def test_older_names_of_an_ecosystem_mean_the_same(alias: str, name: str) -> None:
    assert eligible(payload("octo/demo", "1.2.3", ecosystem=alias))[0].ecosystem == name
