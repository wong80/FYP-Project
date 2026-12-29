from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from tools.dependabot.commands import CommandError, Runner
from tools.dependabot.github import GitHub, GitHubError, PullRequest
from tools.dependabot.plan import Alert, Files, FixError, Plan, Skip, Target
from tools.dependabot.pull_request import branch_name, describe, title
from tools.dependabot.report import Outcome, Status, difference, outcome
from tools.dependabot.repository import Repository
from tools.dependabot.targets import group, plan

SURPRISES = (AttributeError, LookupError, OSError, RuntimeError, TypeError, ValueError)
FORBIDDEN = 403


@dataclass(frozen=True)
class Settings:
    link: str
    labels: tuple[str, ...]
    dry_run: bool


class Automation:
    def __init__(
        self, api: GitHub, repository: Repository, run: Runner, settings: Settings
    ) -> None:
        self._api = api
        self._repository = repository
        self._run = run
        self._settings = settings
        self._remote = repository.remote_state()
        repository.fetch(self._remote.default_branch)
        self._files = repository.files(self._remote.commit)

    def fix(self, alerts: Iterable[Alert]) -> Iterator[Outcome]:
        for target in group(alerts, self._files):
            try:
                yield from self._fix(target)
            except FixError as error:
                yield outcome(Status.FAILED, target, str(error))
            except SURPRISES as error:
                detail = f"unexpected {type(error).__name__}: {error}"
                yield outcome(Status.FAILED, target, detail)

    def _fix(self, target: Target) -> Iterator[Outcome]:
        changes = plan(target, self._files)
        if isinstance(changes, Skip):
            status = Status.SKIPPED if changes.fixed else Status.ATTENTION
            yield outcome(status, target, changes.reason)
            return
        name = branch_name(target.alerts[0])
        for branch in (name, f"{name}-fix"):
            pulls = self._api.pull_requests(branch)
            if branch not in self._remote.branches:
                yield from self._propose(target, branch, pulls)
                return
            self._repository.fetch(branch)
            solved, unsolved = _split(target, self._repository.files(self._remote.branches[branch]))
            if solved:
                yield from self._follow_up(solved, branch, pulls)
            if not unsolved:
                return
            target = unsolved
        yield outcome(Status.ATTENTION, target, f"{name} and {name}-fix already exist")

    def _follow_up(
        self, target: Target, branch: str, pulls: list[PullRequest]
    ) -> Iterator[Outcome]:
        if any(pull.open for pull in pulls):
            url = next(pull.url for pull in pulls if pull.open)
            yield outcome(Status.SKIPPED, target, f"already proposed in {url}")
        elif pulls:
            detail = f"{pulls[0].url} was closed; delete the branch {branch} to get a new one"
            yield outcome(Status.SKIPPED, target, detail)
        else:
            yield from self._open(target, self._plan(target), branch)

    def _propose(self, target: Target, branch: str, pulls: list[PullRequest]) -> Iterator[Outcome]:
        if any(pull.open for pull in pulls):
            yield outcome(Status.SKIPPED, target, f"already proposed in {pulls[0].url}")
            return
        changes = self._plan(target)
        if self._settings.dry_run:
            yield from self._open(target, changes, branch)
            return
        with self._repository.workspace(self._remote.commit) as workspace:
            workspace.write(changes.edits)
            for command in changes.commands:
                self._run(command.argv, workspace.folder / command.directory)
            solved, unsolved = _split(target, workspace)
            if solved is None:
                raise FixError(_leftover(target))
            message = title(solved, changes)
            commit = workspace.commit((*changes.edits, *changes.generated), message)
            self._push(solved, commit, branch)
        yield from self._open(solved, changes, branch)
        if unsolved:
            yield outcome(Status.FAILED, unsolved, _leftover(unsolved))

    def _plan(self, target: Target) -> Plan:
        changes = plan(target, self._files)
        if isinstance(changes, Skip):
            raise FixError(changes.reason)
        return changes

    def _push(self, target: Target, commit: str, branch: str) -> None:
        try:
            self._repository.push(commit, branch)
        except CommandError as error:
            if target.ecosystem != "actions":
                raise
            raise FixError(
                f"{error}\nThe token of a workflow may not change workflow files, "
                f"so update {target.package} by hand"
            ) from error

    def _open(self, target: Target, changes: Plan, branch: str) -> Iterator[Outcome]:
        text = {
            "title": title(target, changes),
            "body": describe(target, changes, self._settings.link),
        }
        if self._settings.dry_run:
            yield self._planned(target, changes, branch, text)
            return
        try:
            pull = self._api.open_pull_request(
                **text, head=branch, base=self._remote.default_branch
            )
        except GitHubError as error:
            advice = (
                '. Turn on "Allow GitHub Actions to create and approve pull requests" under '
                "Settings > Actions > General > Workflow permissions"
                if error.status == FORBIDDEN
                else ""
            )
            raise FixError(
                f"{branch} is pushed but has no pull request: {error}{advice}"
            ) from error
        yield outcome(Status.OPENED, target, pull.url)
        try:
            self._api.add_labels(pull.number, self._settings.labels)
        except FixError as error:
            yield outcome(Status.ATTENTION, target, f"the labels could not be set: {error}")

    def _planned(self, target: Target, changes: Plan, branch: str, text: dict[str, str]) -> Outcome:
        fix: dict[str, object] = {
            **text,
            "alerts": [alert.number for alert in target.alerts],
            "base": self._remote.default_branch,
            "branch": branch,
            "commands": [
                {"argv": list(command.argv), "directory": command.directory}
                for command in changes.commands
            ],
            "edits": {
                path: difference(path, self._files.read(path) or "", new)
                for path, new in changes.edits.items()
            },
            "labels": list(self._settings.labels),
            "manifest": target.manifest,
            "package": target.package,
        }
        planned = outcome(Status.PLANNED, target, text["title"])
        return Outcome(
            planned.status, planned.alerts, planned.detail, planned.package, planned.manifest, fix
        )


def _split(target: Target, files: Files) -> tuple[Target | None, Target | None]:
    solved = tuple(alert for alert in target.alerts if _solved(alert, target.manifest, files))
    unsolved = tuple(alert for alert in target.alerts if alert not in solved)
    return (
        Target(target.manifest, solved) if solved else None,
        Target(target.manifest, unsolved) if unsolved else None,
    )


def _solved(alert: Alert, manifest: str, files: Files) -> bool:
    try:
        rest = plan(Target(manifest, (alert,)), files)
    except (FixError, *SURPRISES):
        return False
    return isinstance(rest, Skip) and rest.fixed


def _leftover(target: Target) -> str:
    return (
        f"{target.manifest} still has a vulnerable {target.package} after the update, "
        "probably because another package asks for it"
    )
