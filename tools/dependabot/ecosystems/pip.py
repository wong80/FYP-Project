import re
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import PurePosixPath
from typing import Any

from tools.dependabot.edits import Change, Changes, Editor, Raised, change_files
from tools.dependabot.plan import (
    Files,
    FixError,
    Plan,
    Skip,
    Target,
    already_fixed,
    beside,
    missing,
    not_declared,
)
from tools.dependabot.requirements import normalise, raise_requirement, requirement_name
from tools.dependabot.versions import Version

OTHER_LOCKS = ("poetry.lock", "pdm.lock")
PROBE = "a declared requirement"
LINE = re.compile(r"[ \t]*#[^\n]*|(?:\\\r?\n|[^\n])+")
ENTRY = re.compile(
    r"(?P<requirement>.*?)(?P<rest>(?:\s|\\\r?\n)+(?:#|--?[A-Za-z]).*|\s*)", re.DOTALL
)
STRING = re.compile(
    r"\"\"\"(?:\\.|[^\\])*?\"\"\"|'''.*?'''|\"(?:\\.|[^\"\\\n])*\"|'[^'\n]*'|#[^\n]*", re.DOTALL
)
UV_LISTS = (
    "dev-dependencies",
    "constraint-dependencies",
    "override-dependencies",
    "build-constraint-dependencies",
)


def plan(target: Target, files: Files) -> Plan | Skip:
    manifest = target.manifest
    if _editor(manifest) is None:
        return Skip(f"{manifest} is not a kind of file this tool can change")
    if files.read(manifest) is None:
        return missing(manifest)
    if PurePosixPath(manifest).name == "pyproject.toml":
        for lock in (beside(manifest, other) for other in OTHER_LOCKS):
            if files.read(lock) is not None:
                return Skip(f"{manifest} is locked by {lock}, which this tool cannot update")
    changes = raise_in(target, files, [manifest, beside(manifest, "constraints.txt")])
    if not changes.raised:
        return not_declared(target, manifest)
    if not changes.edits:
        return already_fixed(target, manifest)
    return Plan(changes.before, changes.edits, notes=changes.notes)


def raise_in(target: Target, files: Files, paths: Iterable[str]) -> Changes:
    editors = {path: edit for path in paths if (edit := _editor(path))}

    def raise_vulnerable(requirement: str, highest: Version) -> Raised:
        raised = raise_requirement(requirement, highest)
        if raised.before is None:
            return raised
        lowest = raised.before.removesuffix(".*")
        if not target.affects(lowest):
            return Raised(requirement, requirement, raised.before)
        return raise_requirement(requirement, target.fix_for(lowest))

    return change_files(target, files, editors, raise_vulnerable)


def _editor(path: str) -> Editor | None:
    name = PurePosixPath(path).name
    if name == "pyproject.toml":
        return _edit_pyproject
    if name == "setup.py":
        return _edit_script
    return _edit_lines if name == "setup.cfg" or name.endswith((".txt", ".in")) else None


def _edit_lines(text: str, package: str, change: Change) -> str:
    def edit(line: re.Match[str]) -> str:
        entry = ENTRY.fullmatch(line[0])
        if entry is None or requirement_name(entry["requirement"]) != normalise(package):
            return line[0]
        if "--hash" in entry["rest"]:
            raise FixError(
                f"{package} is pinned with hashes, so the file must be generated again "
                "with the tool that made it"
            )
        return change(entry["requirement"]) + entry["rest"]

    return LINE.sub(edit, text)


def _edit_pyproject(text: str, package: str, change: Change) -> str:
    tomllib.loads(text)

    def declared(string: re.Match[str]) -> bool:
        probe = f'{text[: string.start()]}"{PROBE}"{text[string.end() :]}'
        return PROBE in _requirements(tomllib.loads(probe))

    return _edit_strings(text, package, change, declared)


def _edit_script(text: str, package: str, change: Change) -> str:
    return _edit_strings(text, package, change, lambda string: bool(re.search("[<>=~]", string[0])))


def _edit_strings(
    text: str, package: str, change: Change, declared: Callable[[re.Match[str]], bool]
) -> str:
    name = normalise(package)

    def edit(string: re.Match[str]) -> str:
        quote, content = string[0][0], string[0][1:-1]
        if quote == "#" or requirement_name(content) != name or not declared(string):
            return string[0]
        return f"{quote}{change(content)}{quote}"

    return STRING.sub(edit, text)


def _requirements(document: Mapping[str, Any]) -> Iterator[object]:
    project = document.get("project", {})
    uv = document.get("tool", {}).get("uv", {})
    yield from project.get("dependencies", [])
    yield from document.get("build-system", {}).get("requires", [])
    for name in UV_LISTS:
        yield from uv.get(name, [])
    for groups in (project.get("optional-dependencies", {}), document.get("dependency-groups", {})):
        for group in groups.values():
            yield from group
