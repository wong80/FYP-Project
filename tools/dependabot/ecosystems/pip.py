import re
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from tools.dependabot.plan import (
    Files,
    FixError,
    Plan,
    Skip,
    Target,
    already_fixed,
    beside,
    not_declared,
)
from tools.dependabot.requirements import Raised, normalise, raise_requirement, requirement_name

type Change = Callable[[str], str]
type Editor = Callable[[str, str, Change], str]

BYTE_ORDER_MARK = "\ufeff"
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


@dataclass(frozen=True)
class Declarations:
    raised: tuple[Raised, ...]
    edits: Mapping[str, str]

    @property
    def before(self) -> str | None:
        return next((entry.before for entry in self.raised if entry.changed and entry.before), None)

    @property
    def notes(self) -> tuple[str, ...]:
        return tuple(
            f"The range `{entry.old.strip()}` did not allow the patched version, "
            f"so it is now `{entry.text.strip()}`."
            for entry in self.raised
            if entry.lifted
        )


def plan(target: Target, files: Files) -> Plan | Skip:
    manifest = target.manifest
    if _editor(manifest) is None:
        return Skip(f"{manifest} is not a kind of file this tool can change")
    if files.read(manifest) is None:
        return Skip(f"{manifest} does not exist on the default branch")
    found = declarations(target, files, [manifest, beside(manifest, "constraints.txt")])
    if not found.raised:
        return not_declared(target, manifest)
    if not found.edits:
        return already_fixed(target, manifest)
    return Plan(found.before, found.edits, notes=found.notes)


def declarations(target: Target, files: Files, paths: Iterable[str]) -> Declarations:
    raised: list[Raised] = []
    edits: dict[str, str] = {}

    def change(requirement: str) -> str:
        raised.append(raise_requirement(requirement, target.patched))
        return raised[-1].text

    for path in dict.fromkeys(paths):
        content, edit = files.read(path), _editor(path)
        if content is None or edit is None:
            continue
        text = content.removeprefix(BYTE_ORDER_MARK)
        try:
            edited = edit(text, normalise(target.package), change)
        except ValueError as error:
            raise FixError(f"{path} cannot be read: {error}") from error
        if edited != text:
            edits[path] = content.removesuffix(text) + edited
    return Declarations(tuple(raised), edits)


def _editor(path: str) -> Editor | None:
    name = PurePosixPath(path).name
    if name == "pyproject.toml":
        return _edit_pyproject
    if name == "setup.py":
        return _edit_script
    return _edit_lines if name == "setup.cfg" or name.endswith((".txt", ".in")) else None


def _edit_lines(text: str, name: str, change: Change) -> str:
    def edit(line: re.Match[str]) -> str:
        entry = ENTRY.fullmatch(line[0])
        if entry is None or requirement_name(entry["requirement"]) != name:
            return line[0]
        if "--hash" in entry["rest"]:
            raise FixError(
                f"{name} is pinned with hashes, so the file must be generated again "
                "with the tool that made it"
            )
        return change(entry["requirement"]) + entry["rest"]

    return LINE.sub(edit, text)


def _edit_pyproject(text: str, name: str, change: Change) -> str:
    tomllib.loads(text)

    def declared(string: re.Match[str]) -> bool:
        probe = f'{text[: string.start()]}"{PROBE}"{text[string.end() :]}'
        return PROBE in _requirements(tomllib.loads(probe))

    return _edit_strings(text, name, change, declared)


def _edit_script(text: str, name: str, change: Change) -> str:
    return _edit_strings(text, name, change, lambda string: bool(re.search("[<>=~]", string[0])))


def _edit_strings(
    text: str, name: str, change: Change, declared: Callable[[re.Match[str]], bool]
) -> str:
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
