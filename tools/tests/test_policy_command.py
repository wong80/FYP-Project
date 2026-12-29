import subprocess
import sys
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]


def git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", *arguments], cwd=root, check=True, capture_output=True)


def policy(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "tools.policy", "--root", str(root), *arguments],
        cwd=REPOSITORY,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def make_repository(root: Path) -> None:
    git(root, "init", "-q")
    (root / "pyproject.toml").write_text("[tool.poe.tasks.check]\ncmd = 'true'\n", encoding="utf-8")
    (root / "ok.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", ".")


def test_a_clean_repository_passes(tmp_path: Path) -> None:
    make_repository(tmp_path)
    result = policy(tmp_path)
    assert (result.returncode, result.stderr) == (0, "")
    assert "2 files" in result.stdout


def test_findings_are_printed_as_locations_and_fail_the_command(tmp_path: Path) -> None:
    make_repository(tmp_path)
    (tmp_path / "bad.py").write_text("x = 1  # why\n", encoding="utf-8")
    (tmp_path / "bad.md").write_text("[x](gone.md) `uv run poe gone`\n", encoding="utf-8")
    result = policy(tmp_path)
    assert result.returncode == 1
    assert "bad.py:1: comment in code: # why" in result.stdout
    assert "bad.md:1: broken link: gone.md" in result.stdout
    assert "bad.md:1: unknown poe task 'gone'" in result.stdout


def test_findings_in_any_language_are_printed_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    make_repository(tmp_path)
    (tmp_path / "bad.py").write_text("x = 1  # a → b\n", encoding="utf-8")
    result = policy(tmp_path)
    assert "bad.py:1: comment in code: # a → b" in result.stdout


def test_ignored_and_deleted_files_are_skipped(tmp_path: Path) -> None:
    make_repository(tmp_path)
    (tmp_path / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (tmp_path / "ignored.py").write_text("x = 1  # why\n", encoding="utf-8")
    (tmp_path / "ok.py").unlink()
    assert policy(tmp_path).returncode == 0


@pytest.mark.parametrize(("documented", "code"), [("deploy/key.json", 0), ("deploy/gone.json", 1)])
def test_a_documented_file_may_be_missing_only_when_git_ignores_it(
    tmp_path: Path, documented: str, code: int
) -> None:
    make_repository(tmp_path)
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "compose.yml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("deploy/key.json\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(f"Save it as `{documented}`.\n", encoding="utf-8")
    result = policy(tmp_path)
    assert result.returncode == code, result.stdout


def test_checking_named_files_only_runs_the_fast_per_file_rules(tmp_path: Path) -> None:
    make_repository(tmp_path)
    (tmp_path / "bad.py").write_text("x = 1  # why\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("x = 1  # why\n", encoding="utf-8")
    result = policy(tmp_path, "bad.py")
    assert result.returncode == 1
    assert "bad.py:1" in result.stdout
    assert "other.py" not in result.stdout


@pytest.mark.proves("ADR-0001")
def test_this_repository_follows_its_own_rules() -> None:
    result = policy(REPOSITORY)
    assert result.returncode == 0, result.stdout


@pytest.mark.proves("ADR-0001")
@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("docs/decisions/0001-a-decision.md", "# A decision\n\n- Status: accepted\n"),
        ("docs/guardrails.md", "| D1 | A rule | enforced |\n"),
        ("src/example.py", "x = 1  # a comment\n"),
        ("README.md", "Run `poe nothing`.\n"),
    ],
)
def test_breaking_a_rule_fails_the_command(tmp_path: Path, name: str, text: str) -> None:
    make_repository(tmp_path)
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    result = policy(tmp_path)
    assert result.returncode == 1, result.stdout
    assert name.split("/")[0] in result.stdout
