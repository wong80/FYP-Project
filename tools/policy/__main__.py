import argparse
import json
import subprocess
import sys
import tomllib
from collections.abc import Collection, Sequence
from fnmatch import fnmatch
from io import TextIOWrapper
from pathlib import Path
from typing import Any, cast

from tools.policy.comments import find_comments
from tools.policy.docs import broken_links, missing_paths, unknown_commands
from tools.policy.files import leaked_secrets, oversized, read_text
from tools.policy.findings import Finding
from tools.policy.traceability import untraceable

SIZE_LIMIT = 500_000
SIZE_ALLOWED = ("data/*.xlsx", "research/notebooks/*", "uv.lock")
FROZEN = ("research/notebooks/*",)


def repository_files(root: Path) -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    paths = sorted({Path(name) for name in listed.split("\0") if name})
    return [path for path in paths if (root / path).is_file()]


def poe_tasks(root: Path) -> set[str]:
    settings = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return set(settings.get("tool", {}).get("poe", {}).get("tasks", {}))


def chiller_commands() -> set[str]:
    from chiller_forecast.cli import command_names

    return command_names()


def check_files(root: Path, paths: Collection[Path]) -> list[Finding]:
    found = leaked_secrets(root, paths)
    for path in paths:
        if any(fnmatch(path.as_posix(), pattern) for pattern in FROZEN):
            continue
        text = read_text(root / path)
        if text is not None:
            found += find_comments(path, text)
    return found


def check_repository(root: Path, paths: Collection[Path]) -> list[Finding]:
    documents = [path for path in paths if path.suffix == ".md"]
    tests = [path for path in paths if path.name.startswith("test_") and path.suffix == ".py"]
    top_level = {path.parts[0] for path in paths if len(path.parts) > 1}
    return [
        *oversized(root, paths, limit=SIZE_LIMIT, allowed=SIZE_ALLOWED),
        *broken_links(root, documents),
        *unknown_commands(root, documents, tasks=poe_tasks(root), cli=chiller_commands()),
        *missing_paths(root, documents, top_level=top_level),
        *untraceable(root, tests),
    ]


def check_edit(root: Path, event: dict[str, Any]) -> int:
    edited = Path(event["tool_input"]["file_path"])
    paths = [path for path in repository_files(root) if root / path == edited]
    found = sorted(set(check_files(root, paths)))
    for finding in found:
        sys.stderr.write(f"{finding}\n")
    return 2 if found else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.policy")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("paths", nargs="*", type=Path, help="only check comments and secrets here")
    parser.add_argument(
        "--hook", action="store_true", help="check the file named by a Claude Code event on stdin"
    )
    options = parser.parse_args(argv)
    root = options.root.resolve()
    for stream in (sys.stdout, sys.stderr):
        cast(TextIOWrapper, stream).reconfigure(encoding="utf-8")
    if options.hook:
        return check_edit(root, json.load(sys.stdin.buffer))
    if options.paths:
        paths = options.paths
        found = check_files(root, paths)
    else:
        paths = repository_files(root)
        found = check_files(root, paths) + check_repository(root, paths)
    for finding in sorted(set(found)):
        sys.stdout.write(f"{finding}\n")
    sys.stdout.write(f"policy: {len(paths)} files, {len(set(found))} findings\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
