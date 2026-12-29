import posixpath
import tomllib
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from tools.dependabot.ecosystems.pip import declarations
from tools.dependabot.plan import (
    Command,
    Files,
    FixError,
    Plan,
    Skip,
    Target,
    already_fixed,
    beside,
)
from tools.dependabot.requirements import normalise

LOCAL_SOURCES = ("virtual", "editable", "directory")


def plan(target: Target, files: Files) -> Plan | Skip:
    lock = target.manifest
    packages = _packages(lock, files)
    if packages is None:
        return Skip(f"{lock} does not exist on the default branch")
    name = normalise(target.package)
    locked = [entry["version"] for entry in packages if entry["name"] == name]
    if not locked:
        return Skip(f"{lock} does not contain {target.package}")
    parse = target.alerts[0].parse
    vulnerable = sorted(filter(target.affects, locked), key=parse)
    declared_in = [
        path
        for manifest in _manifests(lock, packages)
        for path in (manifest, beside(manifest, "constraints.txt"))
    ]
    found = declarations(target, files, declared_in)
    reported = any(alert.manifest != lock for alert in target.alerts)
    if not vulnerable and not (reported and found.edits):
        return already_fixed(target, lock)
    argv = ["uv", "lock", "--no-build"]
    for entry in packages:
        if not entry.get("wheels"):
            argv += ["--no-binary-package", entry["name"]]
    if vulnerable:
        newer = any(parse(version) > target.patched for version in locked)
        argv += ["--upgrade-package", f"{name}{'>=' if newer else '=='}{target.patched}"]
    return Plan(
        before=vulnerable[0] if vulnerable else found.before,
        edits=found.edits,
        commands=(Command(tuple(argv), str(PurePosixPath(lock).parent)),),
        generated=(lock,),
        notes=found.notes,
    )


def workspace_lock(manifest: str, files: Files) -> str:
    path = PurePosixPath(manifest)
    if path.name == "pyproject.toml":
        for directory in path.parents:
            lock = str(directory / "uv.lock")
            packages = _packages(lock, files)
            if packages is not None and manifest in _manifests(lock, packages):
                return lock
    return manifest


def _packages(lock: str, files: Files) -> list[Mapping[str, Any]] | None:
    content = files.read(lock)
    if content is None:
        return None
    try:
        packages: list[Mapping[str, Any]] = tomllib.loads(content).get("package", [])
    except ValueError as error:
        raise FixError(f"{lock} cannot be read: {error}") from error
    return packages


def _manifests(lock: str, packages: list[Mapping[str, Any]]) -> list[str]:
    directories = ["."]
    for entry in packages:
        directories += [entry["source"][kind] for kind in LOCAL_SOURCES if kind in entry["source"]]
    paths = [
        posixpath.normpath(posixpath.join(posixpath.dirname(lock), directory, "pyproject.toml"))
        for directory in directories
    ]
    return [path for path in dict.fromkeys(paths) if not path.startswith("..")]
