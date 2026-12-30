import subprocess
from collections.abc import Mapping
from pathlib import Path


class Sandbox:
    def __init__(self, folder: Path, default_branch: str = "main") -> None:
        self.remote = folder / "remote.git"
        self.clone = folder / "clone"
        self.default_branch = default_branch
        self._author = folder / "author"
        self.git(folder, "init", "--quiet", "--bare", f"-b{default_branch}", str(self.remote))
        self.git(folder, "clone", "--quiet", str(self.remote), str(self._author))
        self.git(self._author, "symbolic-ref", "HEAD", f"refs/heads/{default_branch}")

    @staticmethod
    def git(folder: Path, *arguments: str) -> str:
        identity = ("-c", "user.name=Author", "-c", "user.email=author@example.com")
        command = ["git", *identity, *arguments]
        return subprocess.run(
            command, cwd=folder, check=True, capture_output=True, encoding="utf-8"
        ).stdout.strip()

    def publish(self, files: Mapping[str, str | bytes], branch: str | None = None) -> str:
        name = branch or self.default_branch
        if branch:
            self.git(self._author, "checkout", "--quiet", "-B", branch, self.default_branch)
        for path, content in files.items():
            file = self._author / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git(self._author, "add", "--all")
        self.git(self._author, "commit", "--quiet", "--message", "Publish")
        self.git(self._author, "push", "--quiet", "origin", f"HEAD:refs/heads/{name}")
        commit = self.git(self._author, "rev-parse", "HEAD")
        self.git(self._author, "checkout", "--quiet", self.default_branch)
        return commit

    def publish_without_files(self, entries: Mapping[str, tuple[str, str]]) -> str:
        branch = f"refs/heads/{self.default_branch}"
        listing = self.git(self.remote, "ls-tree", branch).splitlines()
        for name, (mode, content) in entries.items():
            blob = self._store(content, "hash-object", "-w", "--stdin")
            listing.append(f"{mode} blob {blob}\t{name}")
        tree = self._store("\n".join(listing) + "\n", "mktree")
        commit = self.git(self.remote, "commit-tree", tree, "-p", branch, "-m", "Publish")
        self.git(self.remote, "update-ref", branch, commit)
        return commit

    def _store(self, content: str, *arguments: str) -> str:
        stored = subprocess.run(
            ["git", *arguments],
            cwd=self.remote,
            input=content.encode(),
            check=True,
            capture_output=True,
        )
        return stored.stdout.decode().strip()

    def merge(self, branch: str) -> None:
        main = f"refs/heads/{self.default_branch}"
        self.git(self.remote, "update-ref", main, f"refs/heads/{branch}")
        self.git(self.remote, "branch", "--quiet", "-D", branch)
        self.git(self._author, "pull", "--quiet", "--ff-only", "origin", self.default_branch)

    def check_out(self, *options: str) -> Path:
        self.git(self.remote.parent, "clone", "--quiet", *options, f"file://{self.remote}", "clone")
        return self.clone

    def branches(self) -> set[str]:
        listing = self.git(self.remote, "for-each-ref", "--format=%(refname:short)", "refs/heads")
        return set(listing.splitlines())

    def read(self, branch: str, path: str) -> bytes:
        command = ["git", "cat-file", "blob", f"refs/heads/{branch}:{path}"]
        return subprocess.run(command, cwd=self.remote, check=True, capture_output=True).stdout

    def changed(self, branch: str) -> dict[str, str]:
        listing = self.git(
            self.remote, "diff", "--name-status", f"{self.default_branch}...{branch}"
        )
        return {
            path: status for status, path in (line.split("\t") for line in listing.splitlines())
        }

    def show(self, branch: str, pattern: str) -> str:
        return self.git(self.remote, "log", "-1", f"--format={pattern}", f"refs/heads/{branch}")
