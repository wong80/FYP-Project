import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from tools.dependabot.plan import Alert, FixError
from tools.dependabot.requirements import NAME
from tools.dependabot.versions import VersionError

SEVERITIES = ("critical", "high", "medium", "low")
UPDATABLE_LOCKS = ("uv.lock", "package-lock.json", "npm-shrinkwrap.json")
OLDER_NAMES = {"gomod": "go", "github_actions": "actions"}
PACKAGE_NAMES = {
    "pip": re.compile(NAME, re.ASCII),
    "npm": re.compile(r"(?:@[A-Za-z0-9~][\w.~-]*/)?[A-Za-z0-9~][\w.~-]*", re.ASCII),
    "go": re.compile(r"(?!.*\.\.)[A-Za-z0-9][\w.~-]*(?:/[\w.~-]+)*", re.ASCII),
    "nuget": re.compile(r"[A-Za-z0-9_][\w.-]*", re.ASCII),
    "actions": re.compile(r"[A-Za-z0-9][\w-]*/[\w.][\w.-]*", re.ASCII),
}
ADVISORY = re.compile(r"GHSA(?:-[0-9a-z]{4}){3}", re.ASCII)
LONGEST_NAME, LONGEST_VERSION = 214, 100


@dataclass(frozen=True)
class Selection:
    eligible: tuple[Alert, ...]
    refused: tuple[tuple[int, str], ...]
    ignored: tuple[str, ...]


def parse_severities(text: str) -> frozenset[str]:
    wanted = frozenset(part.strip().lower() for part in text.split(",") if part.strip())
    if not wanted or not wanted <= set(SEVERITIES):
        raise FixError(f"the severity filter {text!r} must be a list of {', '.join(SEVERITIES)}")
    return wanted


def select(payloads: Iterable[Mapping[str, Any]], severities: Collection[str]) -> Selection:
    eligible: list[Alert] = []
    refused: list[tuple[int, str]] = []
    ignored: list[str] = []
    for payload in payloads:
        try:
            alert = _read(payload)
            if reason := _reason_to_ignore(alert, severities):
                ignored.append(reason)
                continue
            _check(alert)
            eligible.append(alert)
        except FixError as error:
            refused.append((payload["number"], str(error)))
        except (AttributeError, LookupError, TypeError) as error:
            refused.append((payload.get("number", 0), f"the alert cannot be read: {error!r}"))
    return Selection(tuple(eligible), tuple(refused), tuple(ignored))


def _read(payload: Mapping[str, Any]) -> Alert:
    dependency, advisory = payload["dependency"], payload["security_advisory"]
    vulnerability = payload["security_vulnerability"]
    ecosystem = dependency["package"]["ecosystem"]
    return Alert(
        number=payload["number"],
        ecosystem=OLDER_NAMES.get(ecosystem, ecosystem),
        package=dependency["package"]["name"],
        manifest=dependency["manifest_path"],
        relationship=dependency.get("relationship") or "unknown",
        severity=vulnerability["severity"].lower(),
        vulnerable=vulnerability["vulnerable_version_range"],
        patched=(vulnerability["first_patched_version"] or {}).get("identifier", ""),
        advisory=advisory["ghsa_id"],
        summary=advisory["summary"],
    )


def _reason_to_ignore(alert: Alert, severities: Collection[str]) -> str | None:
    if alert.severity not in severities:
        return "severity"
    if not alert.patched:
        return "no patched version"
    locked = PurePosixPath(alert.manifest).name in UPDATABLE_LOCKS
    return "transitive" if alert.relationship == "transitive" and not locked else None


def _check(alert: Alert) -> None:
    names = PACKAGE_NAMES.get(alert.ecosystem)
    if names is None:
        return
    if len(alert.package) > LONGEST_NAME or not names.fullmatch(alert.package):
        raise FixError(f"{alert.package[:80]!r} is not a {alert.ecosystem} package name")
    parts = alert.manifest.split("/")
    if not alert.manifest.isprintable() or any(
        part in ("", ".", "..") or part.startswith("-") for part in parts
    ):
        raise FixError(f"{alert.manifest[:80]!r} is not a path inside the repository")
    if not ADVISORY.fullmatch(alert.advisory):
        raise FixError(f"{alert.advisory[:80]!r} is not an advisory identifier")
    try:
        if len(alert.patched) > LONGEST_VERSION:
            raise VersionError(alert.patched)
        alert.affects(alert.patched)
    except VersionError as error:
        raise FixError(str(error)) from error
