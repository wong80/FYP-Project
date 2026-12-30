import re
import subprocess
from collections.abc import Collection
from fnmatch import fnmatch
from pathlib import Path

from tools.policy.findings import Finding

PRIVATE_FILES = (".env", "secrets.h", "*service-account.json")
SECRETS = {
    "Google API key": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "private key": re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    "GitHub token": re.compile(r"gh[pousr]_[0-9A-Za-z]{36}|github_pat_[0-9A-Za-z_]{40}"),
    "AWS access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "Firebase database URL": re.compile(
        r"https://(?!example|your-)[a-z0-9-]+(?:\.[a-z0-9-]+)?\.(?:firebasedatabase\.app|firebaseio\.com)"
    ),
}


def oversized(
    root: Path, paths: Collection[Path], *, limit: int, allowed: Collection[str]
) -> list[Finding]:
    found = []
    for path in paths:
        size = (root / path).stat().st_size
        if size > limit and not any(fnmatch(path.as_posix(), pattern) for pattern in allowed):
            found.append(Finding(path, 1, f"{size} bytes is over the {limit} byte limit"))
    return found


def is_ignored(root: Path, path: str) -> bool:
    answer = subprocess.run(
        ["git", "check-ignore", "--quiet", "--", path], cwd=root, capture_output=True, check=False
    )
    return answer.returncode == 0


def read_text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def is_private(path: Path) -> bool:
    return any(fnmatch(path.name, pattern) for pattern in PRIVATE_FILES)


def leaked_secrets(root: Path, paths: Collection[Path]) -> list[Finding]:
    found = []
    for path in paths:
        if is_private(path):
            found.append(
                Finding(path, 1, "private file that git can see; remove it from git and ignore it")
            )
        text = read_text(root / path)
        if text is None:
            continue
        for kind, pattern in SECRETS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                found.append(Finding(path, line, f"possible {kind}; rotate it and remove it"))
    return found
