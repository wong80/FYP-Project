import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
DOCKERFILE = (ROOT / "service" / "Dockerfile").read_text("utf-8")
TASKS = SETTINGS["tool"]["poe"]["tasks"]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
CI = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))


def pinned_uv() -> str:
    version = re.search(r"^FROM astral/uv:(\d+\.\d+\.\d+) AS uv$", DOCKERFILE, re.MULTILINE)
    assert version is not None
    return version[1]


@pytest.mark.proves("ADR-0002")
def test_ci_and_the_image_use_the_same_uv() -> None:
    texts = {path.name: path.read_text("utf-8") for path in WORKFLOWS}
    users = {name: text for name, text in texts.items() if "astral-sh/setup-uv@" in text}
    assert "ci.yml" in users
    for name, text in users.items():
        steps = text.count("astral-sh/setup-uv@")
        assert re.findall(r"^ +version: (\S+)$", text, re.MULTILINE) == [pinned_uv()] * steps, name


def test_a_newer_commit_only_stops_the_checks_of_its_own_pull_request() -> None:
    group = "ci-${{ github.event.pull_request.number || github.sha }}"
    assert CI["concurrency"] == {"group": group, "cancel-in-progress": True}


@pytest.mark.proves("ADR-0002")
@pytest.mark.parametrize("job", ["check", "evidence", "firmware"])
def test_whatever_needs_no_docker_is_tried_on_windows_too(job: str) -> None:
    systems = CI["jobs"][job].get("strategy", {}).get("matrix", {}).get("system", [])
    assert [name.split("-")[0] for name in systems] == ["ubuntu", "windows"]


@pytest.mark.proves("ADR-0002")
def test_every_place_uses_the_same_python() -> None:
    python = (ROOT / ".python-version").read_text("utf-8").strip()
    assert SETTINGS["project"]["requires-python"] == f"=={python}.*"
    images = re.findall(r"^FROM python:(\d+\.\d+)", DOCKERFILE, re.MULTILINE)
    assert set(images) == {python}


@pytest.mark.proves("ADR-0010")
def test_the_lock_file_can_be_updated_without_running_foreign_code() -> None:
    locked = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))["package"]
    foreign = [package for package in locked if "registry" in package["source"]]
    source_only = {(p["name"], p["version"]) for p in foreign if not p.get("wheels")}
    metadata = SETTINGS["tool"]["uv"].get("dependency-metadata", [])
    assert {(entry["name"], entry["version"]) for entry in metadata} == source_only


def commands(task: Any) -> Iterator[str]:
    for step in task.get("sequence", [task]):
        if isinstance(step, dict):
            yield step["cmd"]


@pytest.mark.proves("ADR-0002")
@pytest.mark.parametrize("name", TASKS)
def test_a_task_needs_no_shell_and_explains_itself(name: str) -> None:
    assert TASKS[name]["help"]
    for command in commands(TASKS[name]):
        assert not re.search(r"[|;&<>`$]", command)


def test_fix_splits_a_long_line_before_it_complains_about_it(tmp_path: Path) -> None:
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    example = tmp_path / "example.py"
    example.write_text(f"VALUES = {[10**9] * 10}\n", "utf-8")
    programs = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])
    result = subprocess.run(
        [sys.executable, "-m", "poethepoet", "-C", str(tmp_path), "fix"],
        env=os.environ | {"PATH": programs},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(example.read_text("utf-8").splitlines()) == 12
