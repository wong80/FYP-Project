import re
import shlex
from pathlib import Path
from typing import Any

import pytest
import yaml

from tools.dependabot.__main__ import parse

FOLDER = Path(__file__).resolve().parents[3] / ".github" / "workflows"
AUTO_FIX, REHEARSAL = "dependabot-auto-fix.yml", "dependabot-rehearsal.yml"
EVENTS = True
PINNED = re.compile(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}")
PERMISSIONS = {"contents": "write", "pull-requests": "write", "vulnerability-alerts": "read"}


def workflow(name: str) -> Any:
    return yaml.safe_load((FOLDER / name).read_text("utf-8"))


def steps() -> list[dict[str, Any]]:
    [job] = workflow(AUTO_FIX)["jobs"].values()
    found: list[dict[str, Any]] = job["steps"]
    return found


def test_it_runs_on_a_schedule_by_hand_and_for_other_repositories() -> None:
    events = workflow(AUTO_FIX)[EVENTS]
    assert set(events) == {"schedule", "workflow_call", "workflow_dispatch"}
    assert events["workflow_call"]["inputs"] == events["workflow_dispatch"]["inputs"]
    assert set(events["workflow_call"]["inputs"]) == {"severity-filter", "extra-labels", "dry-run"}


def test_the_schedule_avoids_the_busy_start_of_the_hour() -> None:
    [schedule] = workflow(AUTO_FIX)[EVENTS]["schedule"]
    assert schedule["cron"].split()[0] not in {"0", "*"}


@pytest.mark.proves("ADR-0010")
def test_the_built_in_token_is_enough_so_no_secret_can_expire() -> None:
    [job] = workflow(AUTO_FIX)["jobs"].values()
    assert workflow(AUTO_FIX)["permissions"] == {}
    assert job["permissions"] == PERMISSIONS
    for name in (AUTO_FIX, REHEARSAL):
        assert "secrets" not in (FOLDER / name).read_text("utf-8")


def test_every_action_is_pinned_to_a_commit() -> None:
    used = [step["uses"] for step in steps() if "uses" in step]
    assert len(used) == 3
    assert [action for action in used if not PINNED.fullmatch(action)] == []


def test_a_caller_gets_the_tool_from_the_commit_of_the_workflow() -> None:
    target, tool = (step["with"] for step in steps() if "checkout" in step.get("uses", ""))
    assert target == {"path": "repository"}
    assert tool["repository"] == "${{ job.workflow_repository }}"
    assert tool["ref"] == "${{ job.workflow_sha }}"
    assert tool["persist-credentials"] is False
    [step] = [step for step in steps() if "run" in step]
    assert step["working-directory"] == tool["path"]


def test_the_command_is_one_the_tool_accepts_and_inputs_stay_out_of_the_script() -> None:
    [step] = [step for step in steps() if "run" in step]
    assert "${{" not in step["run"]
    script = step["run"].replace('"$SEVERITY"', "critical").replace('"$LABELS"', "'a, b'")
    for option, dry_run in (("--dry-run", True), ("", False)):
        words = shlex.split(script.replace("$DRY_RUN", option))
        start = words.index("tools.dependabot") + 1
        launcher, arguments = words[:start], words[start:]
        assert launcher == ["uv", "run", "--no-project", "python", "-m", "tools.dependabot"]
        options = parse(arguments, {"GITHUB_REPOSITORY": "octo/demo"})
        assert (options.severity, options.labels) == ("critical", "a, b")
        assert (options.dry_run, options.directory) == (dry_run, Path("../repository"))
    assert step["env"]["SEVERITY"] == "${{ inputs.severity-filter || 'critical,high' }}"
    assert step["env"]["DRY_RUN"] == "${{ inputs.dry-run && '--dry-run' || '' }}"


def test_a_changed_tool_is_rehearsed_with_the_real_workflow_and_real_alerts() -> None:
    rehearsal = workflow(REHEARSAL)
    [job] = rehearsal["jobs"].values()
    assert job["uses"] == f"./.github/workflows/{AUTO_FIX}"
    assert job["with"] == {"dry-run": True}
    assert job["permissions"] == PERMISSIONS
    assert set(rehearsal[EVENTS]["push"]["paths"]) == {
        "tools/dependabot/**",
        f".github/workflows/{AUTO_FIX}",
        f".github/workflows/{REHEARSAL}",
    }
