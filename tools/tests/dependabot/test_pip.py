import tomllib

import pytest

from tools.dependabot.ecosystems.pip import plan
from tools.dependabot.plan import FixError
from tools.tests.dependabot.samples import Tree, after, alert, planned, skipped, target

REQUIREMENTS = """\
-r base.txt
--index-url https://pypi.org/simple
flask==3.0.0
Requests==2.28.0  # keep in step with the proxy
requests-toolbelt==1.0.0
urllib3>=1.26,<3 ; python_version < "3.10"
# requests==2.28.0
"""


def test_only_the_affected_line_of_a_requirements_file_changes() -> None:
    tree = Tree({"requirements.txt": REQUIREMENTS})
    outcome = planned(plan(target(alert()), tree))
    assert outcome.edits == {
        "requirements.txt": REQUIREMENTS.replace("Requests==2.28.0  #", "Requests==2.32.4  #")
    }
    assert (outcome.before, outcome.commands, outcome.notes) == ("2.28.0", (), ())


@pytest.mark.parametrize("written", ["foo-bar", "foo_bar", "Foo.Bar", "FOO--bar"])
def test_names_match_the_way_pip_matches_them(written: str) -> None:
    tree = Tree({"requirements.txt": f"{written}==1.0\nfoo==1.0\nfoo-bar-baz==1.0\n"})
    outcome = plan(target(alert("foo-bar", "1.1")), tree)
    assert after(outcome, tree) == {
        "requirements.txt": f"{written}==1.1\nfoo==1.0\nfoo-bar-baz==1.0\n"
    }


def test_every_entry_for_the_package_is_raised_and_not_only_the_first() -> None:
    text = (
        'requests==2.28.0 ; python_version < "3.10"\nrequests==2.31.0 ; python_version >= "3.10"\n'
    )
    tree = Tree({"requirements.txt": text})
    raised = after(plan(target(alert()), tree), tree)["requirements.txt"]
    assert raised.count("requests==2.32.4 ;") == 2


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_line_endings_byte_order_mark_and_missing_last_newline_survive(ending: str) -> None:
    text = f"\ufeffrequests==2.28.0{ending}flask==3.0.0"
    tree = Tree({"requirements.txt": text})
    assert after(plan(target(alert()), tree), tree)["requirements.txt"] == text.replace(
        "2.28.0", "2.32.4"
    )


def test_a_sibling_constraints_file_follows_the_manifest() -> None:
    tree = Tree(
        {
            "service/requirements.txt": "requests>=2.28\n",
            "service/constraints.txt": "requests==2.28.1\nflask==3.0.0\n",
            "constraints.txt": "requests==2.28.1\n",
        }
    )
    outcome = plan(target(alert(manifest="service/requirements.txt")), tree)
    assert planned(outcome).edits == {
        "service/requirements.txt": "requests>=2.32.4\n",
        "service/constraints.txt": "requests==2.32.4\nflask==3.0.0\n",
    }
    assert planned(outcome).before == "2.28"


def test_a_newer_pin_in_the_constraints_file_is_not_lowered() -> None:
    tree = Tree({"requirements.txt": "requests>=2.28\n", "constraints.txt": "requests==2.34.0\n"})
    assert planned(plan(target(alert()), tree)).edits == {"requirements.txt": "requests>=2.32.4\n"}


def test_a_package_pinned_only_in_the_constraints_file_is_raised_there() -> None:
    tree = Tree({"requirements.txt": "flask==3.0.0\n", "constraints.txt": "requests==2.28.1\n"})
    outcome = planned(plan(target(alert()), tree))
    assert outcome.edits == {"constraints.txt": "requests==2.32.4\n"}
    assert outcome.before == "2.28.1"


def test_a_constraints_file_can_be_the_manifest_itself() -> None:
    tree = Tree({"constraints.txt": "requests==2.28.1\n"})
    outcome = planned(plan(target(alert(manifest="constraints.txt")), tree))
    assert outcome.edits == {"constraints.txt": "requests==2.32.4\n"}


def test_a_moved_upper_limit_is_explained() -> None:
    tree = Tree({"requirements.txt": "requests>=1.2,<2\n"})
    outcome = planned(plan(target(alert()), tree))
    assert outcome.edits == {"requirements.txt": "requests>=2.32.4,<3\n"}
    assert len(outcome.notes) == 1
    assert "`requests>=1.2,<2`" in outcome.notes[0]
    assert "`requests>=2.32.4,<3`" in outcome.notes[0]


def test_hashes_of_the_old_release_are_never_left_behind() -> None:
    text = "requests==2.28.0 \\\n    --hash=sha256:aaaa \\\n    --hash=sha256:bbbb\nflask==3.0.0\n"
    with pytest.raises(FixError, match="hash"):
        plan(target(alert()), Tree({"requirements.txt": text}))
    other = planned(plan(target(alert("flask", "3.1.1")), Tree({"requirements.txt": text})))
    assert other.edits["requirements.txt"] == text.replace("flask==3.0.0", "flask==3.1.1")


@pytest.mark.parametrize(
    "text", ["requests==2.32.4\n", "requests>=2.33\n", "requests==2.33.1\nrequests>=2.32.4\n"]
)
def test_an_already_fixed_manifest_needs_nothing(text: str) -> None:
    outcome = skipped(plan(target(alert()), Tree({"requirements.txt": text})))
    assert outcome.fixed
    assert outcome.reason == "requirements.txt has no vulnerable version of requests"


@pytest.mark.parametrize(
    "text", ["flask==3.0.0\n", "# requests==2.28.0\n", "requests-toolbelt==1.0\n", ""]
)
def test_a_package_the_manifest_does_not_declare_is_skipped(text: str) -> None:
    outcome = skipped(plan(target(alert()), Tree({"requirements.txt": text})))
    assert not outcome.fixed
    assert "requests" in outcome.reason
    assert "requirements.txt" in outcome.reason


def test_a_missing_manifest_and_an_unknown_file_type_are_skipped() -> None:
    assert "does not exist" in skipped(plan(target(alert()), Tree())).reason
    lock = target(alert(manifest="poetry.lock"))
    assert "poetry.lock" in skipped(plan(lock, Tree({"poetry.lock": ""}))).reason


PYPROJECT = """\
[project]
name = "requests-proxy"
version = "1.0"
description = "Wraps requests>=2.28"
keywords = ["requests"]
dependencies = [
    "requests", # requests>=2.28 is what we need
    'Requests[socks]>=2.28,<3',
    "requests-toolbelt>=1.0",
]

[project.optional-dependencies]
old = ["requests~=2.28.1 ; python_version < \\"3.10\\""]

[dependency-groups]
dev = [{ include-group = "lint" }, "requests==2.28.0"]
lint = ["ruff"]

[build-system]
requires = ["hatchling", "requests>=2.0"]

[tool.uv]
constraint-dependencies = ["requests<2.31"]
"""


def test_every_place_in_a_pyproject_that_declares_the_package_is_raised() -> None:
    tree = Tree({"pyproject.toml": PYPROJECT})
    outcome = plan(target(alert(manifest="pyproject.toml")), tree)
    text = after(outcome, tree)["pyproject.toml"]
    changed = tomllib.loads(text)
    assert changed["project"]["dependencies"] == [
        "requests>=2.32.4",
        "Requests[socks]>=2.32.4,<3",
        "requests-toolbelt>=1.0",
    ]
    assert changed["project"]["optional-dependencies"]["old"] == [
        'requests~=2.32.4 ; python_version < "3.10"'
    ]
    assert changed["dependency-groups"]["dev"] == [{"include-group": "lint"}, "requests==2.32.4"]
    assert changed["build-system"]["requires"] == ["hatchling", "requests>=2.32.4"]
    assert changed["tool"]["uv"]["constraint-dependencies"] == ["requests>=2.32.4,<2.33"]


def test_text_in_a_pyproject_that_only_looks_like_a_requirement_stays() -> None:
    tree = Tree({"pyproject.toml": PYPROJECT})
    text = after(plan(target(alert(manifest="pyproject.toml")), tree), tree)["pyproject.toml"]
    assert 'description = "Wraps requests>=2.28"' in text
    assert 'keywords = ["requests"]' in text
    assert "# requests>=2.28 is what we need" in text
    assert "'Requests[socks]>=2.32.4,<3'" in text
    assert text.count("\n") == PYPROJECT.count("\n")


def test_a_single_line_array_is_edited_too() -> None:
    text = '[project]\nname = "a"\nversion = "1"\ndependencies = ["flask>=3", "requests>=2.28"]\n'
    tree = Tree({"pyproject.toml": text})
    outcome = plan(target(alert(manifest="pyproject.toml")), tree)
    assert after(outcome, tree)["pyproject.toml"] == text.replace("2.28", "2.32.4")


def test_a_pyproject_that_cannot_be_parsed_is_an_error() -> None:
    tree = Tree({"pyproject.toml": 'dependencies = ["requests>=2.28"'})
    with pytest.raises(FixError, match=r"pyproject\.toml"):
        plan(target(alert(manifest="pyproject.toml")), tree)


SETUP = """\
from setuptools import setup

setup(
    name="requests",
    install_requires=[
        "requests>=2.28",
        'requests [socks] == 2.28.0',
    ],
)
"""


def test_quoted_requirements_in_a_setup_script_are_raised() -> None:
    tree = Tree({"setup.py": SETUP})
    text = after(plan(target(alert(manifest="setup.py")), tree), tree)["setup.py"]
    assert text == SETUP.replace(">=2.28", ">=2.32.4").replace("== 2.28.0", "== 2.32.4")


def test_requirement_lines_in_setup_cfg_are_raised() -> None:
    text = "[options]\ninstall_requires =\n    requests>=2.28\n    flask\n"
    tree = Tree({"setup.cfg": text})
    outcome = plan(target(alert(manifest="setup.cfg")), tree)
    assert after(outcome, tree)["setup.cfg"] == text.replace("2.28", "2.32.4")


@pytest.mark.parametrize("lock", ["poetry.lock", "pdm.lock"])
@pytest.mark.parametrize("folder", ["", "backend/"])
def test_projects_locked_by_another_tool_are_left_alone(folder: str, lock: str) -> None:
    manifest = f"{folder}pyproject.toml"
    project = '[project]\ndependencies = ["requests>=2.28,<3"]\n'
    tree = Tree({manifest: project, f"{folder}{lock}": ""})
    outcome = skipped(plan(target(alert(manifest=manifest)), tree))
    assert f"{folder}{lock}" in outcome.reason
    assert not outcome.fixed


def test_the_highest_patched_version_of_all_alerts_is_used() -> None:
    tree = Tree({"requirements.txt": "requests==2.9.0\n"})
    alerts = (alert(patched="2.9.2", number=1), alert(patched="2.10.0", number=2))
    assert after(plan(target(*alerts), tree), tree) == {"requirements.txt": "requests==2.10.0\n"}


def test_pins_for_different_pythons_stay_in_their_own_release_line() -> None:
    old, new = 'numpy=={}; python_version < "3.9"\n', 'numpy=={}; python_version >= "3.9"\n'
    tree = Tree({"requirements.txt": old.format("1.26.0") + new.format("2.0.0")})
    first = alert("numpy", "1.26.4", number=1)
    second = alert("numpy", "2.0.2", number=2, vulnerable=">= 2.0.0, < 2.0.2")
    both = after(plan(target(first, second), tree), tree)
    assert both == {"requirements.txt": old.format("1.26.4") + new.format("2.0.2")}
    only_new = after(plan(target(second), tree), tree)
    assert only_new == {"requirements.txt": old.format("1.26.0") + new.format("2.0.2")}


@pytest.mark.parametrize("written", ["numpy>=1.26.4,<2", "numpy==1.26.4", "numpy==1.26.*"])
def test_a_release_line_without_the_vulnerability_needs_nothing(written: str) -> None:
    tree = Tree({"requirements.txt": f"{written}\n"})
    newer = alert("numpy", "2.0.2", vulnerable=">= 2.0.0, < 2.0.2")
    assert skipped(plan(target(newer), tree)).fixed
