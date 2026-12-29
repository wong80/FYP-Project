import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from tools.tests.dependabot.fake_github import (
    ALERTS_TOKEN,
    RETIRED,
    ROOT,
    WORKFLOW_TOKEN,
    Answer,
)
from tools.tests.dependabot.harness import Automation, locks, minimist, npm_files
from tools.tests.dependabot.samples import payload

BRANCH = "dependabot/pip/requests"
OLD, FIXED = "requests==2.28.0\nflask==3.0.0\n", "requests==2.32.4\nflask==3.0.0\n"
PULLS = ("POST", f"{ROOT}/pulls")


def test_a_vulnerable_requirement_becomes_a_labelled_pull_request(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    result = automation.start("--labels=security")
    assert result.code == 0
    assert automation.sandbox.read(BRANCH, "requirements.txt") == FIXED.encode()
    assert automation.sandbox.changed(BRANCH) == {"requirements.txt": "M"}
    title = "Bump requests from 2.28.0 to 2.32.4"
    assert automation.sandbox.show(BRANCH, "%s") == title
    opened, labelled = automation.server.writes
    assert {name: opened.body[name] for name in ("title", "head", "base")} == {
        "title": title,
        "head": BRANCH,
        "base": "main",
    }
    assert "security/dependabot/7" in opened.body["body"]
    assert automation.server.labels == {100: ["dependencies", "security"]}
    assert labelled.path == f"{ROOT}/issues/100/labels"
    assert "https://github.com/octo/demo/pull/100" in result.log


def test_the_alerts_token_only_reads_alerts(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.start()
    used = {
        request.path.rpartition("/")[2]: request.headers["authorization"].removeprefix("Bearer ")
        for request in automation.server.received
    }
    assert used == {"alerts": ALERTS_TOKEN, "pulls": WORKFLOW_TOKEN, "labels": WORKFLOW_TOKEN}


def test_a_second_run_does_not_propose_the_same_fix_again(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.start()
    writes = len(automation.server.writes)
    result = automation.start()
    assert result.code == 0
    assert len(automation.server.writes) == writes
    assert automation.sandbox.branches() == {"main", BRANCH}
    assert "https://github.com/octo/demo/pull/100" in result.log


def test_a_branch_with_other_work_makes_room_for_a_second_name(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.sandbox.publish({"notes.txt": "x"}, BRANCH)
    assert automation.start().code == 0
    assert automation.server.writes[0].body["head"] == f"{BRANCH}-fix"
    assert automation.sandbox.read(f"{BRANCH}-fix", "requirements.txt") == FIXED.encode()


def test_two_taken_branches_leave_the_alert_for_later(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.sandbox.publish({"notes.txt": "x"}, BRANCH)
    automation.sandbox.publish({"notes.txt": "x"}, f"{BRANCH}-fix")
    result = automation.start()
    assert (result.code, automation.server.writes) == (0, [])
    assert "::warning" in result.log
    assert f"{BRANCH}-fix" in result.log


def test_an_open_pull_request_is_respected_even_without_its_branch(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.server.add_pull(BRANCH)
    result = automation.start()
    assert (result.code, automation.server.writes) == (0, [])
    assert automation.sandbox.branches() == {"main"}
    assert "pull/100" in result.log


def test_a_newer_patch_gets_its_own_pull_request_that_names_all_it_fixes(
    automation: Automation,
) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.start()
    automation.server.alerts.append(payload(patched="2.33.0", number=8))
    for _ in range(2):
        assert automation.start().code == 0
        assert len(automation.server.pulls) == 2
    second = automation.server.writes[2].body
    assert second["head"] == f"{BRANCH}-fix"
    assert second["title"] == "Bump requests from 2.28.0 to 2.33.0"
    assert "dependabot/7" in second["body"]
    assert "dependabot/8" in second["body"]


def test_an_alert_that_the_default_branch_already_solves_is_not_claimed(
    automation: Automation,
) -> None:
    automation.publish(
        {"requirements.txt": "requests==2.32.0\n"}, payload(patched="2.31.0"), payload(number=8)
    )
    assert automation.start().code == 0
    body = automation.server.writes[0].body["body"]
    assert "dependabot/8" in body
    assert "dependabot/7" not in body


def test_the_same_package_in_three_files_is_fixed_as_branch_names_become_free(
    automation: Automation,
) -> None:
    files = {f"{folder}/requirements.txt": OLD for folder in "abc"}
    alerts = [payload(manifest=path, number=number) for number, path in enumerate(files, 1)]
    automation.publish(files, *alerts)
    first = automation.start()
    assert first.code == 0
    assert automation.sandbox.changed(BRANCH) == {"a/requirements.txt": "M"}
    assert automation.sandbox.changed(f"{BRANCH}-fix") == {"b/requirements.txt": "M"}
    assert [line for line in first.log.splitlines() if "c/requirements.txt" in line] == [
        line for line in first.log.splitlines() if line.startswith("::warning")
    ]
    automation.sandbox.merge(BRANCH)
    automation.server.pulls[0]["state"] = "closed"
    assert automation.start().code == 0
    assert automation.sandbox.changed(BRANCH) == {"c/requirements.txt": "M"}
    assert [pull["head"]["ref"] for pull in automation.server.pulls] == [
        BRANCH,
        f"{BRANCH}-fix",
        BRANCH,
    ]


def test_a_fix_that_solves_two_files_is_proposed_once(automation: Automation) -> None:
    automation.publish(
        {"requirements.txt": "requests>=2.28.0\n", "constraints.txt": "requests==2.28.0\n"},
        payload(),
        payload(manifest="constraints.txt", number=8),
    )
    assert automation.start().code == 0
    assert automation.sandbox.changed(BRANCH) == {"requirements.txt": "M", "constraints.txt": "M"}
    assert automation.sandbox.branches() == {"main", BRANCH}
    assert len(automation.server.pulls) == 1


def test_a_closed_pull_request_is_a_decision_and_is_not_repeated(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.start()
    automation.server.pulls[0]["state"] = "closed"
    result = automation.start()
    assert result.code == 0
    assert len(automation.server.pulls) == 1
    assert "closed" in result.log


def test_a_refused_pull_request_is_explained_and_tried_again(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    refusal = "GitHub Actions is not permitted to create or approve pull requests."
    automation.server.answers[PULLS] = Answer(403, {"message": refusal})
    for _ in range(2):
        result = automation.start()
        assert result.code == 1
        assert refusal in result.log
        assert "Allow GitHub Actions to create and approve pull requests" in result.log
    del automation.server.answers[PULLS]
    assert automation.start().code == 0
    assert automation.server.pulls[0]["head"]["ref"] == BRANCH
    assert automation.sandbox.branches() == {"main", BRANCH}


def test_labels_that_cannot_be_set_do_not_fail_the_run(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.server.answers["POST", f"{ROOT}/issues/100/labels"] = Answer(
        422, {"message": "Validation Failed"}
    )
    result = automation.start("--labels=missing")
    assert result.code == 0
    assert len(automation.server.pulls) == 1
    assert "labels" in result.log


def test_one_failing_alert_does_not_stop_the_others(automation: Automation) -> None:
    hashed = "requests==2.28.0 --hash=sha256:00\n"
    automation.publish(
        {"a/requirements.txt": hashed, "b/requirements.txt": "flask==3.0.0\n"},
        payload(manifest="a/requirements.txt", severity="critical"),
        payload("flask", "3.1.1", manifest="b/requirements.txt", number=8),
    )
    result = automation.start()
    assert result.code == 1
    assert "::error" in result.log
    assert "hashes" in result.log
    assert [pull["head"]["ref"] for pull in automation.server.pulls] == ["dependabot/pip/flask"]


def test_a_surprise_in_one_file_does_not_stop_the_others(automation: Automation) -> None:
    files = npm_files() | {"web/package-lock.json": '{"packages": {"node_modules/x": null}}'}
    automation.publish(files, minimist(severity="critical", number=1), payload())
    result = automation.start()
    assert result.code == 1
    assert len(automation.server.pulls) == 1


def test_a_surprise_while_a_tool_runs_does_not_stop_the_others(automation: Automation) -> None:
    def broken(argv: Sequence[str], directory: Path) -> None:
        raise KeyError(argv[0], directory.name)

    automation.publish(npm_files(), minimist(severity="critical", number=1), payload())
    automation.tools.effects["npm"] = broken
    result = automation.start()
    assert result.code == 1
    assert "KeyError" in result.log
    assert len(automation.server.pulls) == 1


def test_a_hostile_alert_is_refused_and_never_reaches_a_command(automation: Automation) -> None:
    automation.publish(
        {"requirements.txt": OLD, "package.json": "{}"},
        payload("--registry=https://example.com", ecosystem="npm", manifest="package.json"),
        payload(patched="2.32.4; touch pwned", number=8),
        payload(number=9),
    )
    result = automation.start()
    assert result.code == 1
    assert automation.tools.calls == []
    assert [pull["head"]["ref"] for pull in automation.server.pulls] == [BRANCH]
    assert result.log.count("::error") == 2


def test_a_lock_file_is_updated_where_it_lives_and_nothing_else_is_committed(
    automation: Automation,
) -> None:
    automation.publish(npm_files(), minimist())
    automation.tools.effects["npm"] = locks("1.2.6")
    assert automation.start().code == 0
    assert automation.sandbox.changed("dependabot/npm/minimist") == {
        "web/package.json": "M",
        "web/package-lock.json": "M",
    }


def test_a_failing_tool_leaves_nothing_behind_for_the_next_fix(automation: Automation) -> None:
    automation.publish(npm_files(), minimist(severity="critical"), payload(number=8))
    result = automation.start()
    assert result.code == 1
    assert "npm is not installed" in result.log
    assert automation.sandbox.branches() == {"main", BRANCH}
    assert automation.sandbox.changed(BRANCH) == {"requirements.txt": "M"}


def test_a_tool_that_leaves_the_vulnerable_version_is_a_failure(automation: Automation) -> None:
    automation.publish(npm_files(), minimist())
    automation.tools.effects["npm"] = locks("1.2.5")
    result = automation.start()
    assert result.code == 1
    assert "still" in result.log
    assert automation.sandbox.branches() == {"main"}


def test_a_partly_solved_package_is_proposed_once_and_the_rest_reported(
    automation: Automation,
) -> None:
    files = npm_files()
    lock = json.loads(files["web/package-lock.json"])
    lock["packages"]["node_modules/mkdirp/node_modules/minimist"] = {"version": "0.0.8"}
    files["web/package-lock.json"] = json.dumps(lock)
    nested = payload(
        "minimist", "0.2.4", ecosystem="npm", manifest="web/package-lock.json", number=8
    )
    automation.publish(files, minimist(vulnerable=">= 1.0.0, < 1.2.6"), nested)
    automation.tools.effects["npm"] = locks("1.2.6")
    for _ in range(2):
        result = automation.start()
        assert result.code == 1
        assert "still" in result.log
        assert len(automation.server.pulls) == 1
    body = automation.server.writes[0].body["body"]
    assert "dependabot/7" in body
    assert "dependabot/8" not in body


def test_nothing_to_fix_needs_no_git_and_no_further_requests(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload(severity="low"), payload(patched=None))
    result = automation.start()
    assert result.code == 0
    assert [request.method for request in automation.server.received] == ["GET"]
    assert result.log == (
        "2 open alerts: 0 to fix, 1 ignored (severity), 1 ignored (no patched version)\n"
    )


def test_the_summary_accounts_for_every_alert(automation: Automation) -> None:
    automation.publish(
        {"requirements.txt": OLD},
        payload(),
        payload("--hostile", number=8),
        payload(severity="low", number=9),
        payload(severity="medium", number=10),
    )
    log = automation.start("--dry-run").log
    assert "4 open alerts: 1 to fix, 1 refused, 2 ignored (severity)\n" in log


def test_the_wanted_severities_can_be_changed(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload(severity="low"))
    assert automation.start("--severity=LOW, medium").code == 0
    assert len(automation.server.pulls) == 1
    result = automation.start("--severity=sever")
    assert result.code == 1
    assert "critical, high, medium, low" in result.log


def test_disabled_alerts_are_a_warning_and_not_a_failure(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD})
    automation.server.answers["GET", f"{ROOT}/dependabot/alerts"] = Answer(
        403, {"message": "Dependabot alerts are disabled for this repository."}
    )
    result = automation.start()
    assert result.code == 0
    assert "::warning" in result.log
    assert "Settings" in result.log


def test_a_rejected_token_fails_the_run_and_is_not_printed(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.environment["DEPENDABOT_ALERTS_TOKEN"] = RETIRED
    result = automation.start()
    assert result.code == 1
    assert "expired or was revoked" in result.log
    assert RETIRED not in result.log + result.out


def test_the_workflow_token_is_enough_once_it_may_read_alerts(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.environment["DEPENDABOT_ALERTS_TOKEN"] = ""
    assert automation.start().code == 1
    automation.server.permissions[WORKFLOW_TOKEN].add("alerts")
    assert automation.start().code == 0


def test_a_token_pasted_with_a_line_break_still_works(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.environment["DEPENDABOT_ALERTS_TOKEN"] = f" {ALERTS_TOKEN}\n"
    assert automation.start().code == 0


def test_no_token_at_all_is_explained(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    automation.environment |= {"DEPENDABOT_ALERTS_TOKEN": "", "GITHUB_TOKEN": ""}
    result = automation.start()
    assert result.code == 1
    assert "DEPENDABOT_ALERTS_TOKEN" in result.log


@pytest.mark.parametrize("name", ["", "demo", "octo/demo/more", "octo/../demo", "octo/demo?x=1"])
def test_a_repository_name_that_is_not_one_is_refused(automation: Automation, name: str) -> None:
    automation.publish({"requirements.txt": OLD}, payload())
    assert automation.start(f"--repository={name}").code == 1
    assert automation.server.received == []


def test_a_token_that_expires_soon_is_announced_before_it_fails(automation: Automation) -> None:
    automation.publish({"requirements.txt": OLD})
    automation.server.expires = "2001-01-01 00:00:00 UTC"
    result = automation.start()
    assert result.code == 0
    assert "::warning" in result.log
    assert "2001-01-01" in result.log


def test_a_rejected_workflow_change_is_explained(automation: Automation) -> None:
    path = ".github/workflows/ci.yml"
    automation.publish(
        {path: "- uses: actions/checkout@v3\n"},
        payload("actions/checkout", "4.1.7", ecosystem="actions", manifest=path),
    )
    hook = automation.sandbox.remote / "hooks/pre-receive"
    hook.write_text(
        "#!/bin/sh\necho 'refusing to allow a GitHub App to update workflow' >&2\nexit 1\n"
    )
    hook.chmod(0o755)
    result = automation.start()
    assert result.code == 1
    assert "refusing to allow a GitHub App" in result.log
    assert "by hand" in result.log


def test_outside_text_cannot_give_orders_to_the_runner(automation: Automation) -> None:
    orders = "1.0\n::set-env name=A::b\n##[add-mask]c"
    automation.publish(
        {"requirements.txt": OLD},
        payload(patched=orders),
        payload("x\r\n::error::y", ecosystem="maven", manifest="::notice::z", number=8),
    )
    automation.environment["GITHUB_REPOSITORY"] = "octo/demo"
    log = automation.start().log
    started = [line for line in log.splitlines() if line.lstrip().startswith("::")]
    assert all(line.startswith(("::error::", "::warning::")) for line in started)
    assert len(started) == 2
    assert "##[" not in log
