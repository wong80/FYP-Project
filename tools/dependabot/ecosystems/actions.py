import re
from pathlib import PurePosixPath

from tools.dependabot.edits import Change, Raised, change_files
from tools.dependabot.plan import (
    Files,
    FixError,
    Plan,
    Skip,
    Target,
    already_fixed,
    missing,
    not_declared,
)
from tools.dependabot.versions import Version, parse_semantic

USES = re.compile(
    r"^(?P<head>\s*(?:-\s+)?[\"']?uses[\"']?\s*:\s*[\"']?"
    r"(?P<action>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?@)(?P<reference>[\w.+-]+)",
    re.ASCII | re.MULTILINE,
)
TAG = re.compile(r"(?P<prefix>v?)(?P<numbers>\d{1,9}(?:\.\d{1,9}){0,2})(?:-[\w.]+)?", re.ASCII)


def plan(target: Target, files: Files) -> Plan | Skip:
    manifest = target.manifest
    if PurePosixPath(manifest).suffix not in (".yml", ".yaml"):
        return Skip(f"{manifest} is not a workflow file")
    if files.read(manifest) is None:
        return missing(manifest)
    changes = change_files(target, files, {manifest: _edit_workflow}, raise_reference)
    if not changes.raised:
        return not_declared(target, manifest)
    if not changes.edits:
        return already_fixed(target, manifest)
    return Plan(changes.before, changes.edits)


def raise_reference(written: str, patched: Version) -> Raised:
    match = TAG.fullmatch(written)
    if match is None:
        raise FixError(f"{written!r} is not a version tag")
    numbers = tuple(int(number) for number in match["numbers"].split("."))
    newest = (*patched.numbers, 0, 0)[: len(numbers)]
    complete = len(numbers) == 3
    before = written.removeprefix("v")
    if not (parse_semantic(written) < patched if complete else numbers < newest):
        return Raised(written, written, before)
    text = str(patched) if complete else ".".join(str(number) for number in newest)
    return Raised(written, f"{match['prefix']}{text}", before)


def _edit_workflow(text: str, package: str, change: Change) -> str:
    def edit(use: re.Match[str]) -> str:
        if use["action"].lower() != package.lower() or not TAG.fullmatch(use["reference"]):
            return use[0]
        return use["head"] + change(use["reference"])

    return USES.sub(edit, text)
