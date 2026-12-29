import re
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.dependabot.commands import Runner
from tools.dependabot.plan import FixError

BRANCHES = "refs/heads/"
GIT = ("git", "--literal-pathspecs")
AS_THE_BOT = (
    "-c",
    "user.name=github-actions[bot]",
    "-c",
    "user.email=41898282+github-actions[bot]@users.noreply.github.com",
    "-c",
    "commit.gpgsign=false",
)


@dataclass(frozen=True)
class RemoteState:
    default_branch: str
    commit: str
    branches: Mapping[str, str]


@dataclass(frozen=True)
class CommitFiles:
    run: Runner
    root: Path
    commit: str

    def read(self, path: str) -> str | None:
        listing = self.run((*GIT, "ls-tree", "-z", self.commit, "--", path), self.root)
        if not listing.startswith("100"):
            return None
        blob = listing.partition("\t")[0].split()[-1]
        return self.run((*GIT, "cat-file", "blob", blob), self.root)


@dataclass(frozen=True)
class Workspace:
    run: Runner
    folder: Path

    def read(self, path: str) -> str | None:
        file = self.folder / path
        if file.is_symlink() or not file.is_file():
            return None
        return file.read_bytes().decode("utf-8", "surrogateescape")

    def write(self, edits: Mapping[str, str]) -> None:
        for path, text in edits.items():
            (self.folder / path).write_bytes(text.encode("utf-8", "surrogateescape"))

    def commit(self, paths: Iterable[str], message: str) -> str:
        existing = [path for path in paths if (self.folder / path).exists()]
        self.run((*GIT, "add", "--", *existing), self.folder)
        if not self.run((*GIT, "diff", "--cached", "--name-only"), self.folder):
            raise FixError("the fix changed nothing")
        self.run((*GIT, *AS_THE_BOT, "commit", "--quiet", "--message", message), self.folder)
        return self.run((*GIT, "rev-parse", "HEAD"), self.folder).strip()


class Repository:
    def __init__(self, folder: Path, run: Runner) -> None:
        self._run = run
        self._root = Path(run((*GIT, "rev-parse", "--show-toplevel"), folder).rstrip("\n"))

    def remote_state(self) -> RemoteState:
        listing = self._git("ls-remote", "--symref", "origin", "HEAD", f"{BRANCHES}dependabot/*")
        default = re.search(rf"^ref: {BRANCHES}(\S+)\tHEAD$", listing, re.MULTILINE)
        commit = re.search(r"^([0-9a-f]+)\tHEAD$", listing, re.MULTILINE)
        if default is None or commit is None:
            raise FixError("the default branch of the remote repository cannot be found")
        branches = re.findall(rf"^([0-9a-f]+)\t{BRANCHES}(\S+)$", listing, re.MULTILINE)
        return RemoteState(default[1], commit[1], {name: tip for tip, name in branches})

    def fetch(self, branch: str) -> None:
        self._git(
            "fetch",
            "--quiet",
            "--no-tags",
            "--no-write-fetch-head",
            "--refmap=",
            "origin",
            f"{BRANCHES}{branch}",
        )

    def files(self, commit: str) -> CommitFiles:
        return CommitFiles(self._run, self._root, commit)

    @contextmanager
    def workspace(self, commit: str) -> Iterator[Workspace]:
        with TemporaryDirectory(prefix="dependabot-") as temporary:
            folder = Path(temporary).resolve() / "repository"
            self._git("worktree", "add", "--quiet", "--detach", str(folder), commit)
            try:
                yield Workspace(self._run, folder)
            finally:
                self._git("worktree", "remove", "--force", str(folder))

    def push(self, commit: str, branch: str) -> None:
        name = f"{BRANCHES}{branch}"
        self._git("push", "--quiet", f"--force-with-lease={name}:", "origin", f"{commit}:{name}")

    def _git(self, *arguments: str) -> str:
        return self._run((*GIT, *arguments), self._root)
