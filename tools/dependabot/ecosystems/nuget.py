import re
from pathlib import PurePosixPath

from tools.dependabot.edits import Change, Raised, change_files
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
from tools.dependabot.versions import Version, VersionError, next_limit, parse_semantic

PROJECTS = (".csproj", ".fsproj", ".vbproj", ".vcxproj", ".props", ".targets")
CENTRAL = "Directory.Packages.props"
REFERENCE = re.compile(
    r"<!--.*?-->|<(?P<tag>PackageReference|PackageVersion|GlobalPackageReference)\b"
    r"(?P<attributes>(?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)"
    r"(?:/>|>.*?</(?P=tag)\s*>)",
    re.DOTALL,
)
NAME = re.compile(r"\s(?:Include|Update)\s*=\s*[\"']\s*([^\"']*?)\s*[\"']")
VERSION = re.compile(
    r"(?P<head>\s(?:Version|VersionOverride)\s*=\s*[\"']|<Version>\s*)"
    r"(?P<version>[^\"'<>]*?)(?P<tail>\s*[\"']|\s*</Version>)"
)
RANGE = re.compile(
    r"(?P<opening>[\[(])(?P<low>[^,\s\])]*)(?:(?P<comma>\s*,\s*)(?P<high>[^,\s\])]*))?(?P<closing>[\])])"
)


def plan(target: Target, files: Files) -> Plan | Skip:
    manifest = target.manifest
    path = PurePosixPath(manifest)
    if path.suffix not in PROJECTS:
        return Skip(f"{manifest} is not a kind of file this tool can change")
    if files.read(manifest) is None:
        return missing(manifest)
    changes = change_files(target, files, {manifest: _edit_project}, raise_range)
    if not changes.raised:
        candidates = [str(directory / CENTRAL) for directory in path.parents]
        central = next((file for file in candidates if files.read(file) is not None), manifest)
        changes = change_files(target, files, {central: _edit_project}, raise_range)
    if not changes.raised:
        return not_declared(target, manifest)
    if not changes.edits:
        return already_fixed(target, manifest)
    lock = beside(manifest, "packages.lock.json")
    restore = Command(("dotnet", "restore", path.name, "--force-evaluate"), str(path.parent))
    locked = files.read(lock) is not None
    return Plan(
        before=changes.before,
        edits=changes.edits,
        commands=(restore,) if locked else (),
        generated=(lock,) if locked else (),
        notes=changes.notes,
    )


def raise_range(written: str, patched: Version) -> Raised:
    match = RANGE.fullmatch(written)
    try:
        if match is None:
            current = parse_semantic(written)
            text = str(patched) if current < patched else written
            return Raised(written, text, written)
        low, high = match["low"], match["high"]
        if low and parse_semantic(low) >= patched:
            return Raised(written, written, low)
        limit = parse_semantic(high) if high else None
    except VersionError as error:
        raise FixError(f"{written!r} is not a version range that can be raised") from error
    comma, closing = match["comma"] or "", match["closing"]
    if limit is None or patched < limit or (closing == "]" and patched == limit):
        return Raised(written, f"[{patched}{comma}{high or ''}{closing}", low or None)
    moved = next_limit(limit, patched) if closing == ")" else str(patched)
    return Raised(written, f"[{patched}{comma}{moved}{closing}", low or None, lifted=True)


def _edit_project(text: str, package: str, change: Change) -> str:
    def edit(reference: re.Match[str]) -> str:
        name = NAME.search(reference["attributes"] or "")
        if name is None or name[1].lower() != package.lower():
            return reference[0]
        return VERSION.sub(
            lambda version: version["head"] + change(version["version"]) + version["tail"],
            reference[0],
        )

    return REFERENCE.sub(edit, text)
