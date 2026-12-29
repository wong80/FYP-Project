import subprocess
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]


def git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", *arguments], cwd=root, check=True, capture_output=True)


def policy(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "tools.policy", "--root", str(root), *arguments],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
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


def test_ignored_and_deleted_files_are_skipped(tmp_path: Path) -> None:
    make_repository(tmp_path)
    (tmp_path / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (tmp_path / "ignored.py").write_text("x = 1  # why\n", encoding="utf-8")
    (tmp_path / "ok.py").unlink()
    assert policy(tmp_path).returncode == 0


def test_checking_named_files_only_runs_the_fast_per_file_rules(tmp_path: Path) -> None:
    make_repository(tmp_path)
    (tmp_path / "bad.py").write_text("x = 1  # why\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("x = 1  # why\n", encoding="utf-8")
    result = policy(tmp_path, "bad.py")
    assert result.returncode == 1
    assert "bad.py:1" in result.stdout
    assert "other.py" not in result.stdout
