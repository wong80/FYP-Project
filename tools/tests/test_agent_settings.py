import json
import subprocess
import sys
from pathlib import Path
from string import Template
from typing import Any

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]
SETTINGS: dict[str, Any] = json.loads((REPOSITORY / ".claude" / "settings.json").read_text("utf-8"))


def run(command: list[str], edited: Path, text: str = "") -> subprocess.CompletedProcess[str]:
    event = {"tool_name": "Edit", "tool_input": {"file_path": str(edited), "new_string": text}}
    return subprocess.run(
        command,
        cwd=REPOSITORY,
        input=json.dumps(event, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def after_edit(root: Path, edited: Path, text: str = "") -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "tools.policy", "--root", str(root), "--hook"]
    return run(command, edited, text)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "repository"
    folder.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    (folder / ".gitignore").write_text("local.py\n", encoding="utf-8")
    return folder


def test_an_agent_hears_about_a_comment_right_after_writing_it(root: Path) -> None:
    edited = root / "example.py"
    edited.write_text("x = 1\ny = 2  # why\n", encoding="utf-8")
    result = after_edit(root, edited)
    assert result.returncode == 2
    assert "example.py:2: comment in code: # why" in result.stderr


@pytest.mark.parametrize("name", ["größe.py", "模型.py"])
@pytest.mark.parametrize("text", ["x", "“quoted”"])
def test_names_and_texts_in_any_language_are_understood_on_windows(
    root: Path, monkeypatch: pytest.MonkeyPatch, name: str, text: str
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    edited = root / name
    edited.write_text("x = 1  # why\n", encoding="utf-8")
    result = after_edit(root, edited, text)
    assert (result.returncode, result.stderr) == (2, f"{name}:1: comment in code: # why\n")


@pytest.mark.parametrize("name", ["clean.py", "local.py", "missing.py", "../outside.py"])
def test_nothing_happens_for_clean_ignored_missing_and_foreign_files(root: Path, name: str) -> None:
    (root / "clean.py").write_text("x = 1\n", encoding="utf-8")
    (root / "local.py").write_text("x = 1  # mine\n", encoding="utf-8")
    (root.parent / "outside.py").write_text("x = 1  # not ours\n", encoding="utf-8")
    result = after_edit(root, (root / name).resolve())
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_the_settings_run_this_check_after_every_edit_without_a_shell() -> None:
    [entry] = SETTINGS["hooks"]["PostToolUse"]
    assert entry["matcher"] == "Edit|Write"
    [hook] = entry["hooks"]
    assert (hook["command"], hook.get("shell")) == ("uv", None)
    folder = {"CLAUDE_PROJECT_DIR": str(REPOSITORY)}
    arguments = [Template(text).substitute(folder) for text in hook["args"]]
    assert arguments[-4:] == ["python", "-m", "tools.policy", "--hook"]
    result = run(["uv", *arguments], REPOSITORY / "pyproject.toml")
    assert result.returncode == 0, result.stderr


def test_agents_may_run_the_checks_but_not_read_secrets() -> None:
    allowed, denied = SETTINGS["permissions"]["allow"], SETTINGS["permissions"]["deny"]
    assert {"Bash(uv sync *)", "Bash(uv run poe check *)", "Bash(uv run poe test *)"} <= set(
        allowed
    )
    assert not any("up" in rule.split() or "firmware-build" in rule for rule in allowed)
    assert "Read(.env)" in denied
    assert "Read(firmware/include/secrets.h)" in denied
