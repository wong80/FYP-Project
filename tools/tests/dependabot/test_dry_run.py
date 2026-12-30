from tools.tests.dependabot.fake_github import ROOT, Answer
from tools.tests.dependabot.harness import Automation, locks, minimist, npm_files
from tools.tests.dependabot.samples import payload
from tools.tests.dependabot.sandbox import Sandbox


def state(automation: Automation) -> tuple[object, ...]:
    clone = automation.clone
    return (
        Sandbox.git(clone, "for-each-ref"),
        Sandbox.git(clone, "status", "--porcelain", "--branch", "--ignored"),
        Sandbox.git(clone, "worktree", "list"),
        sorted(entry.name for entry in (clone / ".git").iterdir()),
        automation.sandbox.git(automation.sandbox.remote, "for-each-ref"),
        list(automation.server.pulls),
        dict(automation.server.labels),
    )


def test_a_dry_run_prints_every_step_and_changes_nothing(automation: Automation) -> None:
    automation.publish({"README.md": "old checkout"}, minimist())
    automation.sandbox.publish(npm_files())
    before = state(automation)
    result = automation.start("--dry-run", "--labels=urgent")
    assert result.code == 0
    assert state(automation) == before
    assert automation.server.writes == []
    assert automation.tools.calls == []
    report = result.report
    assert (report["dry_run"], report["repository"]) == (True, "octo/demo")
    assert (report["skipped"], report["failed"]) == ([], [])
    fix = report["fixes"][0]
    assert "Bumps [minimist]" in fix.pop("body")
    assert fix == {
        "alerts": [7],
        "base": "main",
        "branch": "dependabot/npm/minimist",
        "commands": [
            {
                "argv": [
                    "npm",
                    "update",
                    "minimist",
                    "--package-lock-only",
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                    "--lockfile-version=3",
                ],
                "directory": "web",
            }
        ],
        "edits": {
            "web/package.json": (
                "--- a/web/package.json\n"
                "+++ b/web/package.json\n"
                "@@ -1 +1 @@\n"
                '-{"dependencies": {"minimist": "^1.2.5"}}\n'
                '+{"dependencies": {"minimist": "^1.2.6"}}\n'
            )
        },
        "labels": ["dependencies", "urgent"],
        "manifest": "web/package-lock.json",
        "new_branch": True,
        "package": "minimist",
        "title": "Bump minimist from 1.2.5 to 1.2.6",
    }


def test_a_dry_run_reports_what_it_would_skip_and_what_would_fail(automation: Automation) -> None:
    automation.publish(
        {"requirements.txt": "requests==2.33.0\n", "a/requirements.txt": "flask @ file:///x\n"},
        payload(),
        payload("flask", "3.1.1", manifest="a/requirements.txt", number=8),
        payload("--hostile", number=9),
    )
    result = automation.start("--dry-run")
    assert result.code == 1
    report = result.report
    assert report["fixes"] == []
    assert [(entry["package"], entry["alerts"]) for entry in report["skipped"]] == [
        ("requests", [7])
    ]
    assert [entry["alerts"] for entry in report["failed"]] == [[9], [8]]
    assert all(entry["reason"] for entry in (*report["skipped"], *report["failed"]))


def test_a_dry_run_knows_about_a_fix_that_is_already_proposed(automation: Automation) -> None:
    automation.publish({"requirements.txt": "requests==2.28.0\n"}, payload())
    automation.start()
    before = state(automation)
    report = automation.start("--dry-run").report
    assert report["fixes"] == []
    assert "pull/100" in report["skipped"][0]["reason"]
    assert state(automation) == before


def test_a_dry_run_says_when_only_the_pull_request_is_missing(automation: Automation) -> None:
    automation.publish({"requirements.txt": "requests==2.28.0\n"}, payload())
    automation.server.answers["POST", f"{ROOT}/pulls"] = Answer(403, {"message": "Not permitted"})
    assert automation.start().code == 1
    fix = automation.start("--dry-run").report["fixes"][0]
    assert (fix["branch"], fix["new_branch"]) == ("dependabot/pip/requests", False)


def test_a_dry_run_promises_exactly_what_a_real_run_does(automation: Automation) -> None:
    old = "requests==2.28.0\n"
    paths = ("a/requirements.txt", "a/constraints.txt", "b/requirements.txt", "c/requirements.txt")
    alerts = [payload(manifest=path, number=number) for number, path in enumerate(paths, 1)]
    automation.publish(npm_files() | dict.fromkeys(paths, old), minimist(), *alerts)
    automation.tools.effects["npm"] = locks("1.2.6")
    report = automation.start("--dry-run").report
    promised = [
        ({name: fix[name] for name in ("title", "body", "base")}, fix["branch"], fix["labels"])
        for fix in report["fixes"]
    ]
    assert automation.start().code == 0
    opened = [request.body for request in automation.server.writes if "title" in request.body]
    assert promised == [
        ({name: body[name] for name in ("title", "body", "base")}, body["head"], ["dependencies"])
        for body in opened
    ]
    assert [entry["alerts"] for entry in report["skipped"]] == [[2], [4]]


def test_the_report_is_only_json_and_cannot_give_orders_to_the_runner(
    automation: Automation,
) -> None:
    summary = "one\n::error::two ##[add-mask]three"
    automation.publish({"requirements.txt": "requests==2.28.0\n"}, payload(summary=summary))
    result = automation.start("--dry-run")
    assert "##[add-mask]three" in result.report["fixes"][0]["body"]
    assert "##[" not in result.out
    assert not any(line.lstrip().startswith("::") for line in result.out.splitlines())


def test_nothing_to_fix_is_still_a_complete_report(automation: Automation) -> None:
    automation.publish({"requirements.txt": "requests==2.28.0\n"})
    assert automation.start("--dry-run").report == {
        "dry_run": True,
        "failed": [],
        "fixes": [],
        "repository": "octo/demo",
        "skipped": [],
    }
