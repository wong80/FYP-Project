import re
from dataclasses import dataclass

from tools.dependabot.plan import FixError
from tools.dependabot.versions import Version, next_limit, parse_python

NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
REQUIREMENT = re.compile(
    rf"(?P<head>\s*{NAME}(?:\s*\[[^\]]*\])?)"
    r"(?:(?P<open>\s*\(?\s*)(?P<clauses>[^;#@()\s][^;#@()]*?))?(?P<tail>\s*\)?\s*(?:;.*)?)",
    re.ASCII | re.DOTALL,
)
CLAUSE = re.compile(
    r"(?P<lead>\s*)(?P<operator>~=|===|==|!=|<=|>=|<|>)(?P<gap>\s*)(?P<version>[^\s,]+)(?P<trail>\s*)"
)
RELEASE = re.compile(r"v?(?:\d+!)?\d+(?:\.\d+)*")
FLOORS = ("===", "==", "~=", ">=", ">")


@dataclass(frozen=True)
class Raised:
    old: str
    text: str
    before: str | None
    lifted: bool = False

    @property
    def changed(self) -> bool:
        return self.text != self.old


@dataclass(frozen=True)
class Clause:
    lead: str
    operator: str
    gap: str
    version: str
    trail: str

    @property
    def wildcard(self) -> bool:
        return self.operator in ("==", "!=") and self.version.endswith(".*")

    @property
    def parsed(self) -> Version:
        return parse_python(self.version.removesuffix(".*") if self.wildcard else self.version)

    def __str__(self) -> str:
        return f"{self.lead}{self.operator}{self.gap}{self.version}{self.trail}"

    def with_version(self, version: str, operator: str = "") -> "Clause":
        return Clause(self.lead, operator or self.operator, self.gap, version, self.trail)


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str | None:
    match = re.match(rf"\s*({NAME})\s*(?:$|[\[(;@#<>=!~])", requirement, re.ASCII)
    return normalise(match[1]) if match else None


def raise_requirement(requirement: str, patched: Version) -> Raised:
    match = REQUIREMENT.fullmatch(requirement)
    if match is None:
        raise FixError(f"{requirement.strip()!r} is not a version range that can be raised")
    clauses = _parse(requirement, match["clauses"])
    before = _before(clauses)
    if _floor(clauses) >= [patched]:
        return Raised(requirement, requirement, before)
    raised = [_raise(clause, patched) for clause in clauses]
    if not _floor(raised) >= [patched]:
        minimum = Clause("", ">=", "", str(patched).removeprefix("v"), "")
        compatible = [index for index, clause in enumerate(raised) if clause.operator == "~="]
        raised.insert(compatible[0] + 1 if compatible else 0, minimum)
    refused = [str(clause).strip() for clause in raised if not _admits(clause, patched)]
    if refused:
        raise FixError(f"{requirement.strip()!r} excludes {patched} through {', '.join(refused)}")
    lifted = any(
        not _admits(clause, patched)
        for clause in clauses
        if clause.wildcard or clause.operator in ("<", "<=", "~=")
    )
    text = ",".join(str(clause) for clause in raised)
    changed = f"{match['head']}{match['open'] or ''}{text}{match['tail']}"
    return Raised(requirement, changed, before, lifted)


def _parse(requirement: str, clauses: str | None) -> list[Clause]:
    matches = [CLAUSE.fullmatch(clause) for clause in clauses.split(",")] if clauses else []
    parsed = [Clause(**match.groupdict()) for match in matches if match]
    if len(parsed) != len(matches):
        raise FixError(f"{requirement.strip()!r} is not a version range that can be raised")
    for clause in parsed:
        if clause.operator == "~=" and len(clause.parsed.numbers) == 1:
            raise FixError(f"{requirement.strip()!r} is not a version range that can be raised")
    return parsed


def _floor(clauses: list[Clause]) -> list[Version]:
    return [max(floors)] if (floors := [c.parsed for c in clauses if c.operator in FLOORS]) else []


def _before(clauses: list[Clause]) -> str | None:
    floors = [clause for clause in clauses if clause.operator in FLOORS]
    return max(floors, key=lambda clause: clause.parsed).version if floors else None


def _raise(clause: Clause, patched: Version) -> Clause:
    text = str(patched).removeprefix("v")
    match clause.operator:
        case ">=" | ">":
            return clause.with_version(text, ">=") if clause.parsed < patched else clause
        case "==" | "===" if not clause.wildcard:
            if clause.parsed.local:
                raise FixError(f"{clause.version} is a local build without a known patched version")
            return clause.with_version(text)
        case "==" if not _admits(clause, patched):
            return clause.with_version(f"{_prefix(patched, len(clause.parsed.numbers))}.*")
        case "~=" if clause.parsed < patched:
            return clause.with_version(_shorten(patched, len(clause.parsed.numbers)))
        case "<" if not _admits(clause, patched):
            return clause.with_version(next_limit(clause.parsed, patched))
        case "<=" if not _admits(clause, patched):
            return clause.with_version(text)
        case _:
            return clause


def _admits(clause: Clause, patched: Version) -> bool:
    limit = clause.parsed
    size = len(limit.numbers)
    if clause.wildcard:
        inside = limit.epoch == patched.epoch and _numbers(patched, size) == limit.numbers
        return inside == (clause.operator == "==")
    match clause.operator:
        case ">=":
            return patched >= limit
        case ">":
            return patched > limit
        case "<":
            early = patched.prerelease and not limit.prerelease and patched.release == limit.release
            return patched < limit and not early
        case "<=":
            return patched <= limit
        case "!=":
            return patched != limit
        case "~=":
            family = limit.numbers[:-1]
            return patched >= limit and (patched.epoch, _numbers(patched, size - 1)) == (
                limit.epoch,
                family,
            )
        case _:
            return patched == limit


def _numbers(version: Version, size: int) -> tuple[int, ...]:
    return (*version.numbers, *[0] * size)[:size]


def _prefix(version: Version, size: int) -> str:
    return ".".join(str(number) for number in _numbers(version, size))


def _shorten(version: Version, size: int) -> str:
    exact = not any(version.numbers[size:])
    return _prefix(version, size) + (RELEASE.sub("", str(version), count=1) if exact else "")
