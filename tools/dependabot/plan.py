from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Protocol

from tools.dependabot.versions import Parse, Version, parse_python, parse_semantic, within


class FixError(Exception):
    pass


@contextmanager
def no_surprises(subject: str) -> Iterator[None]:
    try:
        yield
    except FixError:
        raise
    except Exception as error:
        raise FixError(f"{subject}: unexpected {type(error).__name__}: {error}") from error


class Files(Protocol):
    def read(self, path: str) -> str | None: ...


@dataclass(frozen=True)
class Alert:
    number: int
    ecosystem: str
    package: str
    manifest: str
    relationship: str
    severity: str
    vulnerable: str
    patched: str
    advisory: str
    summary: str

    @property
    def parse(self) -> Parse:
        return parse_python if self.ecosystem == "pip" else parse_semantic

    @property
    def version(self) -> Version:
        return self.parse(self.patched)

    def affects(self, version: str) -> bool:
        return within(self.vulnerable, self.parse(version), self.parse)


@dataclass(frozen=True)
class Target:
    manifest: str
    alerts: tuple[Alert, ...]

    @property
    def ecosystem(self) -> str:
        return self.alerts[0].ecosystem

    @property
    def package(self) -> str:
        return self.alerts[0].package

    @property
    def patched(self) -> Version:
        return max(alert.version for alert in self.alerts)

    def affects(self, version: str) -> bool:
        return any(alert.affects(version) for alert in self.alerts)

    def fix_for(self, version: str) -> Version:
        current = self.alerts[0].parse(version)
        fixes = [alert.version for alert in self.alerts if not self.affects(alert.patched)]
        return min((fix for fix in fixes if fix > current), default=self.patched)


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]
    directory: str


@dataclass(frozen=True)
class Plan:
    before: str | None
    edits: Mapping[str, str] = field(default_factory=dict)
    commands: tuple[Command, ...] = ()
    generated: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Skip:
    reason: str
    fixed: bool = False


def already_fixed(target: Target, path: str) -> Skip:
    return Skip(f"{path} has no vulnerable version of {target.package}", fixed=True)


def missing(path: str) -> Skip:
    return Skip(f"{path} does not exist on the default branch")


def not_locked(target: Target, lock: str) -> Skip:
    return Skip(f"{lock} does not contain {target.package}", fixed=True)


def not_declared(target: Target, path: str) -> Skip:
    return Skip(
        f"{path} does not declare {target.package} in a form this tool can change; "
        "it may be a transitive dependency"
    )


def beside(path: str, name: str) -> str:
    return str(PurePosixPath(path).parent / name)
