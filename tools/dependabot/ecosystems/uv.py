import posixpath
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any

from tools.dependabot.ecosystems.pip import raise_in
from tools.dependabot.plan import (
    Command,
    Files,
    FixError,
    Plan,
    Skip,
    Target,
    already_fixed,
    beside,
    missing,
    not_locked,
)
from tools.dependabot.requirements import normalise

LOCAL_SOURCES = ("virtual", "editable", "directory")


def plan(target: Target, files: Files) -> Plan | Skip:
    lock = target.manifest
    content = _read(lock, files)
    if content is None:
        return missing(lock)
    packages = content.get("package", [])
    name = normalise(target.package)
    locked = [entry["version"] for entry in packages if entry["name"] == name]
    if not locked:
        return not_locked(target, lock)
    parse = target.alerts[0].parse
    vulnerable = sorted(filter(target.affects, locked), key=parse)
    declared_in = [
        path
        for manifest in _manifests(lock, packages)
        for path in (manifest, beside(manifest, "constraints.txt"))
    ]
    changes = raise_in(target, files, declared_in)
    reported = any(alert.manifest != lock for alert in target.alerts)
    if not vulnerable and not (reported and changes.edits):
        return already_fixed(target, lock)
    argv = ["uv", "lock", "--no-build", *_exemptions(content, name)]
    if vulnerable:
        fix = target.fix_for(vulnerable[0])
        newer = any(parse(version) > fix for version in locked)
        argv += ["--upgrade-package", f"{name}{'>=' if newer else '=='}{fix}"]
    return Plan(
        before=vulnerable[0] if vulnerable else changes.before,
        edits=changes.edits,
        commands=(Command(tuple(argv), str(PurePosixPath(lock).parent)),),
        generated=(lock,),
        notes=changes.notes,
    )


def workspace_lock(manifest: str, files: Files) -> str:
    path = PurePosixPath(manifest)
    if path.name == "pyproject.toml":
        for directory in path.parents:
            lock = str(directory / "uv.lock")
            content = _read(lock, files)
            if content is not None and manifest in _manifests(lock, content.get("package", [])):
                return lock
    return manifest


def _exemptions(content: Mapping[str, Any], upgraded: str) -> Iterator[str]:
    metadata = content.get("manifest", {}).get("dependency-metadata", [])
    declared = {(entry["name"], entry.get("version")) for entry in metadata}
    for entry in content["package"]:
        name, version = entry["name"], entry.get("version")
        known = not declared.isdisjoint({(name, version), (name, None)})
        if any(kind in entry["source"] for kind in LOCAL_SOURCES):
            yield from ("--no-binary-package", name)
        elif known and name != upgraded and not entry.get("wheels"):
            yield from ("--no-binary-package", name, "--upgrade-package", f"{name}=={version}")


def _read(lock: str, files: Files) -> Mapping[str, Any] | None:
    content = files.read(lock)
    if content is None:
        return None
    try:
        return tomllib.loads(content)
    except ValueError as error:
        raise FixError(f"{lock} cannot be read: {error}") from error


def _manifests(lock: str, packages: Sequence[Mapping[str, Any]]) -> list[str]:
    directories = ["."]
    for entry in packages:
        directories += [entry["source"][kind] for kind in LOCAL_SOURCES if kind in entry["source"]]
    paths = [
        posixpath.normpath(posixpath.join(posixpath.dirname(lock), directory, "pyproject.toml"))
        for directory in directories
    ]
    return [path for path in dict.fromkeys(paths) if not path.startswith("..")]
