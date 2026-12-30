from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace

from tools.dependabot.commands import CommandError, Runner
from tools.dependabot.github import GitHub, GitHubError, PullRequest
from tools.dependabot.plan import Alert, Files, FixError, Plan, Skip, Target, no_surprises
from tools.dependabot.pull_request import branch_name, describe, title
from tools.dependabot.report import Outcome, Status, difference, outcome
from tools.dependabot.repository import Repository
from tools.dependabot.targets import group, plan, split

FORBIDDEN = 403
ALLOW_PULL_REQUESTS = (
    '. Turn on "Allow GitHub Actions to create and approve pull requests" under '
    "Settings > Actions > General > Workflow permissions"
)


@dataclass(frozen=True)
class Settings:
    link: str
    labels: tuple[str, ...]
    dry_run: bool


@dataclass(frozen=True)
class EditedFiles:
    files: Files
    edits: Mapping[str, str]

    def read(self, path: str) -> str | None:
        return self.edits[path] if path in self.edits else self.files.read(path)


@dataclass(frozen=True)
class Branch:
    name: str
    files: Files | None
    pulls: tuple[PullRequest, ...]

    @property
    def open_pull(self) -> PullRequest | None:
        return next((pull for pull in self.pulls if pull.open), None)


class Automation:
    def __init__(
        self, api: GitHub, repository: Repository, run: Runner, settings: Settings
    ) -> None:
        self._api = api
        self._repository = repository
        self._run = run
        self._settings = settings
        self._remote = repository.remote_state()
        self._branches: dict[str, Branch] = {}
        repository.fetch(self._remote.default_branch)
        self._files = repository.files(self._remote.commit)

    def fix(self, alerts: Iterable[Alert]) -> Iterator[Outcome]:
        for target in group(alerts, self._files):
            try:
                with no_surprises(target.manifest):
                    yield from self._fix(target)
            except FixError as error:
                yield outcome(Status.FAILED, target, str(error))

    def _fix(self, target: Target) -> Iterator[Outcome]:
        changes = plan(target, self._files)
        if isinstance(changes, Skip):
            status = Status.SKIPPED if changes.fixed else Status.ATTENTION
            yield outcome(status, target, changes.reason)
            return
        vulnerable = waiting = split(target, self._files)[1] or target
        name = branch_name(target.alerts[0])
        free = []
        for branch in map(self._look_up, (name, f"{name}-fix")):
            if branch.files is not None:
                solved, unsolved = split(waiting, branch.files)
                if solved:
                    yield from self._follow_up(solved, branch)
                if unsolved is None:
                    return
                waiting = unsolved
            elif branch.open_pull:
                yield outcome(Status.SKIPPED, waiting, f"already in {branch.open_pull.url}")
                return
            else:
                free.append(branch)
        if free:
            yield from self._propose(vulnerable, waiting, changes, free[0])
        else:
            detail = f"{name} and {name}-fix are in use, so this fix waits until one is deleted"
            yield outcome(Status.ATTENTION, waiting, detail)

    def _look_up(self, name: str) -> Branch:
        if name not in self._branches:
            tip = self._remote.branches.get(name)
            if tip:
                self._repository.fetch(name)
            files = self._repository.files(tip) if tip else None
            self._branches[name] = Branch(name, files, tuple(self._api.pull_requests(name)))
        return self._branches[name]

    def _follow_up(self, target: Target, branch: Branch) -> Iterator[Outcome]:
        if branch.open_pull:
            yield outcome(Status.SKIPPED, target, f"already in {branch.open_pull.url}")
        elif branch.pulls:
            detail = (
                f"{branch.pulls[0].url} was closed. Dismiss the alert, or delete the branch "
                f"{branch.name} to get a new pull request"
            )
            yield outcome(Status.SKIPPED, target, detail)
        else:
            changes = plan(target, self._files)
            if isinstance(changes, Skip):
                raise FixError(changes.reason)
            yield from self._open(target, changes, branch, new=False)

    def _propose(
        self, vulnerable: Target, waiting: Target, changes: Plan, branch: Branch
    ) -> Iterator[Outcome]:
        if self._settings.dry_run:
            edited = replace(branch, files=EditedFiles(self._files, changes.edits))
            yield from self._open(vulnerable, changes, edited, new=True)
            return
        with self._repository.workspace(self._remote.commit) as workspace:
            workspace.write(changes.edits)
            for command in changes.commands:
                self._run(command.argv, workspace.folder / command.directory)
            solved, _ = split(vulnerable, workspace)
            proposed, unsolved = split(waiting, workspace)
            if solved is None or proposed is None:
                raise FixError(leftover(waiting))
            paths = (*changes.edits, *changes.generated)
            commit = workspace.commit(paths, title(solved, changes))
        self._push(target=solved, commit=commit, branch=branch.name)
        pushed = replace(branch, files=self._repository.files(commit))
        self._branches[branch.name] = pushed
        yield from self._open(solved, changes, pushed, new=True)
        if unsolved:
            yield outcome(Status.FAILED, unsolved, leftover(unsolved))

    def _push(self, *, target: Target, commit: str, branch: str) -> None:
        try:
            self._repository.push(commit, branch)
        except CommandError as error:
            if target.ecosystem != "actions":
                raise
            raise FixError(
                f"{error}\nThe token of a workflow may not change workflow files, "
                f"so update {target.package} by hand"
            ) from error

    def _open(
        self, target: Target, changes: Plan, branch: Branch, *, new: bool
    ) -> Iterator[Outcome]:
        text = {
            "title": title(target, changes),
            "body": describe(target, changes, self._settings.link),
            "base": self._remote.default_branch,
        }
        if self._settings.dry_run:
            pull = PullRequest(0, f"the planned branch {branch.name}", open=True)
            self._branches[branch.name] = replace(branch, pulls=(pull,))
            fix = {**text, "branch": branch.name, "new_branch": new, **self._details(changes)}
            yield outcome(Status.PLANNED, target, text["title"], fix)
            return
        try:
            pull = self._api.open_pull_request(**text, head=branch.name)
        except GitHubError as error:
            advice = ALLOW_PULL_REQUESTS if error.status == FORBIDDEN else ""
            detail = f"{branch.name} is pushed but has no pull request: {error}{advice}"
            raise FixError(detail) from error
        self._branches[branch.name] = replace(branch, pulls=(pull,))
        yield outcome(Status.OPENED, target, pull.url)
        try:
            self._api.add_labels(pull.number, self._settings.labels)
        except FixError as error:
            detail = f"{pull.url} is open, but its labels could not be set: {error}"
            yield outcome(Status.ATTENTION, target, detail)

    def _details(self, changes: Plan) -> dict[str, object]:
        return {
            "commands": [
                {"argv": list(command.argv), "directory": command.directory}
                for command in changes.commands
            ],
            "edits": {
                path: difference(path, self._files.read(path) or "", new)
                for path, new in changes.edits.items()
            },
            "labels": list(self._settings.labels),
        }


def leftover(target: Target) -> str:
    return (
        f"{target.manifest} still has a vulnerable {target.package} after the update, "
        "probably because another package asks for it"
    )
