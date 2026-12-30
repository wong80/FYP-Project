import pytest

from tools.dependabot.ecosystems.nuget import plan, raise_range
from tools.dependabot.plan import Alert, Command, FixError
from tools.dependabot.versions import parse_semantic
from tools.tests.dependabot.samples import Tree, after, alert, planned, skipped, target


@pytest.mark.parametrize(
    ("written", "patched", "expected", "lifted"),
    [
        ("12.0.1", "13.0.1", "13.0.1", False),
        ("[12.0.1]", "13.0.1", "[13.0.1]", False),
        ("[12.0.1,13.0.0)", "12.0.3", "[12.0.3,13.0.0)", False),
        ("[12.0.1, )", "13.0.1", "[13.0.1, )", False),
        ("(12.0.1,)", "13.0.1", "[13.0.1,)", False),
        ("(,13.0.0)", "12.0.3", "[12.0.3,13.0.0)", False),
        ("[12.0.1,13.0.0)", "13.0.1", "[13.0.1,14.0.0)", True),
        ("[12.0.1, 12.9]", "13.0.1", "[13.0.1, 13.0.1]", True),
        ("[12.0.1,13.0.1)", "13.0.1", "[13.0.1,13.0.2)", True),
        ("[12.0.1,13.0.1]", "13.0.1", "[13.0.1,13.0.1]", False),
        ("13.0.3", "13.0.1", "13.0.3", False),
        ("[13.0.1,)", "13.0.1", "[13.0.1,)", False),
    ],
)
def test_the_minimum_rises_and_the_notation_stays(
    written: str, patched: str, expected: str, lifted: bool
) -> None:
    raised = raise_range(written, parse_semantic(patched))
    assert (raised.text, raised.lifted) == (expected, lifted)


@pytest.mark.parametrize(
    ("written", "before"),
    [
        ("12.0.1", "12.0.1"),
        ("[12.0.1,13.0.0)", "12.0.1"),
        ("[12.0.1,14.0.0)", "12.0.1"),
        ("(,13.0.0)", None),
        ("(,14.0.0)", None),
    ],
)
def test_the_old_minimum_is_reported_for_the_title(written: str, before: str | None) -> None:
    assert raise_range(written, parse_semantic("13.0.1")).before == before


@pytest.mark.parametrize("written", ["12.*", "*", "$(JsonVersion)", "", "[12.0.1", "[1,2,3]"])
def test_a_floating_or_indirect_version_needs_a_person(written: str) -> None:
    with pytest.raises(FixError, match="version range"):
        raise_range(written, parse_semantic("13.0.1"))


PROJECT = """\ufeff<Project Sdk="Microsoft.NET.Sdk">\r
  <ItemGroup>\r
    <PackageReference Include="Newtonsoft.Json" Version="12.0.1" />\r
    <PackageReference Version='12.0.1' Condition="'$(Old)' > '1'" Include='newtonsoft.json'/>\r
    <PackageReference Include="Newtonsoft.Json.Bson" Version="1.0.1" />\r
    <PackageReference Update="Newtonsoft.Json">\r
      <Version>12.0.1</Version>\r
      <PrivateAssets>all</PrivateAssets>\r
    </PackageReference>\r
    <!-- <PackageReference Include="Newtonsoft.Json" Version="9.0.1" /> -->\r
  </ItemGroup>\r
</Project>"""
CENTRAL = """\
<Project>
  <ItemGroup>
    <PackageVersion Include="Newtonsoft.Json" Version="12.0.1" />
  </ItemGroup>
</Project>
"""


def json_net(manifest: str = "src/App/App.csproj") -> Alert:
    return alert("Newtonsoft.Json", "13.0.1", ecosystem="nuget", manifest=manifest)


def test_every_reference_is_raised_and_nothing_else_changes() -> None:
    tree = Tree({"src/App/App.csproj": PROJECT})
    outcome = planned(plan(target(json_net()), tree))
    assert outcome.edits == {"src/App/App.csproj": PROJECT.replace("12.0.1", "13.0.1")}
    assert (outcome.before, outcome.commands) == ("12.0.1", ())


@pytest.mark.parametrize("central", ["Directory.Packages.props", "src/Directory.Packages.props"])
def test_a_version_kept_in_the_central_file_is_raised_there(central: str) -> None:
    reference = '<Project><PackageReference Include="Newtonsoft.Json" /></Project>'
    tree = Tree({"src/App/App.csproj": reference, "Directory.Packages.props": CENTRAL})
    tree[central] = CENTRAL
    outcome = planned(plan(target(json_net()), tree))
    assert outcome.edits == {central: CENTRAL.replace("12.0.1", "13.0.1")}


def test_a_lock_file_next_to_the_project_is_restored_again() -> None:
    tree = Tree({"src/App/App.csproj": PROJECT, "src/App/packages.lock.json": "{}"})
    outcome = planned(plan(target(json_net()), tree))
    assert outcome.commands == (
        Command(("dotnet", "restore", "App.csproj", "--force-evaluate"), "src/App"),
    )
    assert outcome.generated == ("src/App/packages.lock.json",)


def test_fixed_unknown_and_unsupported_projects_are_skipped() -> None:
    fixed = Tree({"src/App/App.csproj": PROJECT.replace("12.0.1", "13.0.3")})
    assert skipped(plan(target(json_net()), fixed)).fixed
    unknown = Tree({"src/App/App.csproj": "<Project></Project>"})
    assert not skipped(plan(target(json_net()), unknown)).fixed
    assert "does not exist" in skipped(plan(target(json_net()), Tree())).reason
    legacy = Tree({"packages.config": '<package id="Newtonsoft.Json" version="12.0.1" />'})
    assert "packages.config" in skipped(plan(target(json_net("packages.config")), legacy)).reason


def test_a_central_file_can_be_the_manifest() -> None:
    tree = Tree({"Directory.Packages.props": CENTRAL})
    found = target(json_net("Directory.Packages.props"))
    assert after(plan(found, tree), tree) == {
        "Directory.Packages.props": CENTRAL.replace("12.0.1", "13.0.1")
    }
