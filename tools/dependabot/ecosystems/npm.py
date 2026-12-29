import json
import posixpath
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from itertools import takewhile
from pathlib import PurePosixPath
from typing import Any

from tools.dependabot.edits import Change, Raised, change_files
from tools.dependabot.plan import (
    Command,
    Files,
    FixError,
    Plan,
    Skip,
    Target,
    already_fixed,
    missing,
    not_declared,
    not_locked,
)
from tools.dependabot.versions import Version, next_limit, parse_semantic

LOCKS = ("npm-shrinkwrap.json", "package-lock.json")
OTHER_LOCKS = ("yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb")
SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
INSTALLED = "node_modules/"
QUIET_LOCK_ONLY = ("--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund")
JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[{}\[\]:,]')
COMPARATOR = re.compile(
    r"\s*(?P<operator>[~^=]|[<>]=?|)(?P<gap>\s*)"
    r"(?P<written>v?\d+(?:\.(?:\d+|[*xX])){0,2}(?:[-+][\w.+-]+)?|[*xX])(?=\s|$|[~^=<>])",
    re.ASCII,
)


@dataclass(frozen=True)
class Comparator:
    operator: str
    gap: str
    written: str

    def __str__(self) -> str:
        return f"{self.operator}{self.gap}{self.written}"

    @property
    def numbers(self) -> tuple[int, ...]:
        parts = re.split("[-+]", self.written.removeprefix("v"), maxsplit=1)[0].split(".")
        return tuple(int(part) for part in takewhile(str.isdigit, parts))

    @property
    def exact(self) -> bool:
        return self.operator in ("", "=") and len(self.numbers) == 3

    @property
    def end(self) -> tuple[int, ...]:
        last = len(self.numbers) - 1
        if self.operator == "^":
            last = next((index for index, number in enumerate(self.numbers) if number), last)
        elif self.operator == "~":
            last = min(last, 1)
        return (*self.numbers[:last], self.numbers[last] + 1)

    @property
    def lowest(self) -> Version | None:
        if self.operator in ("<", "<=") or not self.numbers:
            return None
        if len(self.numbers) == 3:
            return parse_semantic(self.written)
        return parse_semantic(_dotted(self.end if self.operator == ">" else self.numbers))

    def allows(self, patched: Version) -> bool:
        if self.operator in (">", ">=") or not self.numbers:
            return True
        if self.operator == "<":
            return patched < parse_semantic(self.written)
        if self.operator == "<=" and len(self.numbers) == 3:
            return patched <= parse_semantic(self.written)
        return not self.exact and patched.numbers < self.end

    def raised_to(self, patched: Version) -> str:
        exactly = replace(self, written=str(patched))
        if self.operator in (">", ">=") or not self.numbers:
            return str(replace(exactly, operator=">="))
        if self.exact:
            return str(exactly)
        if self.operator in ("<", "<="):
            if self.allows(patched):
                return str(self)
            limit = next_limit(parse_semantic(self.written), patched)
            return str(exactly if self.operator == "<=" else replace(self, written=limit))
        caret, tilde = replace(exactly, operator="^"), replace(exactly, operator="~")
        usual = caret if self.operator == "^" or len(self.numbers) == 1 else tilde
        if not self.allows(patched):
            return str(usual)
        same = [style for style in (usual, caret, tilde) if style.end == self.end]
        return str(same[0]) if same else f">={patched} <{_dotted((*self.end, 0, 0)[:3])}"


def plan(target: Target, files: Files) -> Plan | Skip:
    manifest = target.manifest
    name = PurePosixPath(manifest).name
    if name in LOCKS:
        return _plan_locked(target, files)
    if name != "package.json":
        return Skip(f"{manifest} belongs to a package manager this tool cannot run")
    if files.read(manifest) is None:
        return missing(manifest)
    for directory in PurePosixPath(manifest).parents:
        for other in OTHER_LOCKS:
            if files.read(str(directory / other)) is not None:
                return Skip(f"{manifest} is locked by {directory / other}, which npm cannot update")
    changes = change_files(target, files, {manifest: _edit_manifest}, raise_range)
    if not changes.raised:
        return not_declared(target, manifest)
    if not changes.edits:
        return already_fixed(target, manifest)
    return Plan(changes.before, changes.edits, notes=changes.notes)


def _plan_locked(target: Target, files: Files) -> Plan | Skip:
    path = target.manifest
    lock = _read(path, files)
    if lock is None:
        return missing(path)
    locked = list(_locked(lock, target.package))
    if not locked:
        return not_locked(target, path)
    editors = dict.fromkeys(_manifests(path, lock), _edit_manifest)
    changes = change_files(target, files, editors, raise_range)
    vulnerable = sorted(filter(target.affects, locked), key=parse_semantic)
    reported = any(alert.manifest != path for alert in target.alerts)
    if not vulnerable and not (reported and changes.edits):
        return already_fixed(target, path)
    keep_format = f"--lockfile-version={lock.get('lockfileVersion', 1)}"
    argv = ("npm", "update", target.package, *QUIET_LOCK_ONLY, keep_format)
    return Plan(
        before=vulnerable[0] if vulnerable else changes.before,
        edits=changes.edits,
        commands=(Command(argv, str(PurePosixPath(path).parent)),),
        generated=(path,),
        notes=changes.notes,
    )


def project_lock(manifest: str, files: Files) -> str:
    path = PurePosixPath(manifest)
    if path.name == "package.json":
        for directory in path.parents:
            for name in LOCKS:
                candidate = str(directory / name)
                lock = _read(candidate, files)
                if lock is not None and manifest in _manifests(candidate, lock):
                    return candidate
    return manifest


def raise_range(written: str, patched: Version) -> Raised:
    alternatives = [_parse(written, part) for part in written.split("||")]
    floors = [_floor(comparators) for comparators in alternatives]
    before = next((str(floor) for floor in floors if floor), None)
    safe = [floor is not None and floor >= patched for floor in floors]
    if all(safe):
        return Raised(written, written, before)
    usable = [
        " ".join(map(str, comparators)) if newer else _raise(comparators, patched)
        for comparators, newer in zip(alternatives, safe, strict=True)
        if newer or all(comparator.allows(patched) for comparator in comparators)
    ]
    if usable:
        return Raised(written, " || ".join(usable), before)
    newest = alternatives[-1]
    pinned = any(comparator.exact for comparator in newest)
    return Raised(written, _raise(newest, patched), before, lifted=not pinned)


def _parse(written: str, part: str) -> list[Comparator]:
    text = part.strip() or "*"
    comparators, position = [], 0
    while position < len(text):
        match = COMPARATOR.match(text, position)
        if match is None:
            raise FixError(f"{written!r} is not a version range that can be raised")
        comparators.append(Comparator(**match.groupdict()))
        position = match.end()
    return comparators


def _floor(comparators: list[Comparator]) -> Version | None:
    floors = [comparator.lowest for comparator in comparators]
    return max((floor for floor in floors if floor), default=None)


def _raise(comparators: list[Comparator], patched: Version) -> str:
    raised = [comparator.raised_to(patched) for comparator in comparators]
    if all(comparator.operator in ("<", "<=") for comparator in comparators):
        raised.insert(0, f">={patched}")
    return " ".join(raised)


def _dotted(numbers: tuple[int, ...]) -> str:
    return ".".join(str(number) for number in numbers)


def _edit_manifest(text: str, package: str, change: Change) -> str:
    json.loads(text)
    parents: list[str] = []
    key = last = ""

    def visit(token: re.Match[str]) -> str:
        nonlocal key, last
        match token[0]:
            case "{" | "[":
                parents.append(key)
                key = ""
            case "}" | "]":
                parents.pop()
                key = ""
            case ":":
                key = last
            case ",":
                key = ""
            case string:
                last = json.loads(string)
                if key == package and len(parents) == 2 and parents[1] in SECTIONS:
                    return json.dumps(change(last))
        return token[0]

    return JSON_TOKEN.sub(visit, text)


def _read(path: str, files: Files) -> Mapping[str, Any] | None:
    content = files.read(path)
    if content is None:
        return None
    try:
        lock: Mapping[str, Any] = json.loads(content)
    except ValueError as error:
        raise FixError(f"{path} cannot be read: {error}") from error
    return lock


def _manifests(path: str, lock: Mapping[str, Any]) -> list[str]:
    projects = [project for project in lock.get("packages", {"": {}}) if INSTALLED not in project]
    paths = [
        posixpath.normpath(posixpath.join(posixpath.dirname(path), project, "package.json"))
        for project in projects
    ]
    return [manifest for manifest in paths if not manifest.startswith("..")]


def _locked(lock: Mapping[str, Any], package: str) -> Iterator[str]:
    if "packages" in lock:
        for path, entry in lock["packages"].items():
            name = entry.get("name", path.rpartition(INSTALLED)[2])
            if INSTALLED in path and name == package and "version" in entry:
                yield entry["version"]
    else:
        yield from _nested(lock.get("dependencies", {}), package)


def _nested(dependencies: Mapping[str, Any], package: str) -> Iterator[str]:
    for name, entry in dependencies.items():
        if name == package and entry["version"][0].isdigit():
            yield entry["version"]
        yield from _nested(entry.get("dependencies", {}), package)
