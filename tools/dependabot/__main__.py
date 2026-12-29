import argparse
import os
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from tools.dependabot.alerts import Selection, parse_severities, select
from tools.dependabot.automation import Automation, Settings
from tools.dependabot.commands import Runner, run
from tools.dependabot.github import SETTING, GitHub, GitHubError, expiry_warning, explain
from tools.dependabot.plan import FixError
from tools.dependabot.pull_request import labels
from tools.dependabot.report import Log, Outcome, Status, as_json
from tools.dependabot.repository import Repository

REPOSITORY = re.compile(r"(?!.*\.\.)[\w.-]+/[\w.-]+", re.ASCII)


def parse(arguments: Sequence[str], environment: Mapping[str, str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m tools.dependabot",
        description="Open pull requests that fix Dependabot alerts.",
    )
    parser.add_argument("--severity", default="critical,high", help="severities to fix")
    parser.add_argument("--labels", default="", help="extra labels for the pull requests")
    parser.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    parser.add_argument("--directory", type=Path, default=Path(), help="checkout to fix")
    parser.add_argument(
        "--repository", default=environment.get("GITHUB_REPOSITORY", ""), help="owner/name"
    )
    return parser.parse_args(arguments)


def main(
    arguments: Sequence[str],
    environment: Mapping[str, str],
    runner: Runner,
    out: TextIO,
    messages: TextIO,
) -> int:
    options = parse(arguments, environment)
    log = Log(messages, annotate=environment.get("GITHUB_ACTIONS") == "true")
    try:
        outcomes = fix(options, environment, runner, log)
    except FixError as error:
        log.write(str(error), "error")
        return 1
    if options.dry_run:
        out.write(as_json(options.repository, outcomes) + "\n")
    return int(any(entry.status == Status.FAILED for entry in outcomes))


def fix(
    options: argparse.Namespace, environment: Mapping[str, str], runner: Runner, log: Log
) -> list[Outcome]:
    if not REPOSITORY.fullmatch(options.repository):
        raise FixError(f"{options.repository!r} is not a repository name such as owner/name")
    severities = parse_severities(options.severity)
    own, workflow = (environment.get(name, "").strip() for name in (SETTING, "GITHUB_TOKEN"))
    if not own and not workflow:
        raise FixError(f"Set {SETTING} or GITHUB_TOKEN to a token that can read Dependabot alerts")
    api = environment.get("GITHUB_API_URL", "https://api.github.com")
    server = environment.get("GITHUB_SERVER_URL", "https://github.com")
    reader = GitHub(api, options.repository, own or workflow)
    payloads = read_alerts(reader, options.repository, server, log, own=bool(own))
    if own and (warning := expiry_warning(reader.expires, datetime.now(UTC))):
        log.write(warning, "warning")
    selection = select(payloads, severities)
    log.write(summary(len(payloads), selection))
    outcomes = [Outcome(Status.FAILED, (number,), reason) for number, reason in selection.refused]
    log.write_all(outcomes)
    if selection.eligible:
        writer = GitHub(api, options.repository, workflow or own)
        settings = Settings(
            f"{server}/{options.repository}", labels(options.labels), options.dry_run
        )
        automation = Automation(writer, Repository(options.directory, runner), runner, settings)
        for entry in automation.fix(selection.eligible):
            log.write_all([entry])
            outcomes.append(entry)
    return outcomes


def read_alerts(
    reader: GitHub, repository: str, server: str, log: Log, *, own: bool
) -> list[dict[str, Any]]:
    try:
        return reader.alerts()
    except GitHubError as error:
        if not error.disabled:
            raise FixError(explain(error, repository, server, own=own)) from error
        log.write(
            f"Dependabot alerts are turned off for {repository}. Turn them on under "
            "Settings > Advanced Security > Dependabot alerts.",
            "warning",
        )
        return []


def summary(total: int, selection: Selection) -> str:
    counts = [f"{len(selection.eligible)} to fix"]
    if selection.refused:
        counts.append(f"{len(selection.refused)} refused")
    for reason, count in Counter(selection.ignored).items():
        counts.append(f"{count} ignored ({reason})")
    return f"{total} open alerts: {', '.join(counts)}"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ, run, sys.stdout, sys.stderr))
