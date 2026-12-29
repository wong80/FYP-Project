import re
from collections.abc import Iterator
from pathlib import PurePosixPath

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
    not_declared,
)
from tools.dependabot.versions import parse_semantic

BLOCK = re.compile(r"(\w+)\s*\(")
REQUIREMENT = re.compile(r"(?P<module>\S+)\s+v(?P<version>\S+)\s*(?P<comment>//.*)?")
INDIRECT = re.compile(r"//\s*indirect\b")


def plan(target: Target, files: Files) -> Plan | Skip:
    manifest, package = target.manifest, target.package
    if PurePosixPath(manifest).name != "go.mod":
        return Skip(f"{manifest} is not a go.mod file")
    text = files.read(manifest)
    if text is None:
        return missing(manifest)
    directives = list(_directives(text))
    versions = [
        requirement["version"]
        for verb, line in directives
        if verb == "require"
        and (requirement := REQUIREMENT.fullmatch(line))
        and requirement["module"] == package
        and not INDIRECT.match(requirement["comment"] or "")
    ]
    if not versions:
        return not_declared(target, manifest)
    if parse_semantic(versions[0]) >= target.patched:
        return already_fixed(target, manifest)
    if any(verb == "replace" and line.split()[0] == package for verb, line in directives):
        raise FixError(f"{manifest} uses a replace directive for {package}, so change that by hand")
    commands = [("go", "get", f"{package}@v{target.patched}"), ("go", "mod", "tidy")]
    generated = [manifest, beside(manifest, "go.sum")]
    if files.read(beside(manifest, "vendor/modules.txt")) is not None:
        commands.append(("go", "mod", "vendor"))
        generated.append(beside(manifest, "vendor"))
    directory = str(PurePosixPath(manifest).parent)
    return Plan(
        before=versions[0],
        commands=tuple(Command(argv, directory) for argv in commands),
        generated=tuple(generated),
    )


def _directives(text: str) -> Iterator[tuple[str, str]]:
    block = ""
    for line in map(str.strip, text.splitlines()):
        if block and line.startswith(")"):
            block = ""
        elif block and line:
            yield block, line
        elif opening := BLOCK.match(line):
            block = opening[1]
        elif " " in line:
            verb, _, rest = line.partition(" ")
            yield verb, rest.strip()
