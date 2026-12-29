import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from difflib import unified_diff
from enum import StrEnum
from io import StringIO
from typing import TextIO

from tools.dependabot.plan import Target


class Status(StrEnum):
    OPENED = "opened"
    PLANNED = "planned"
    SKIPPED = "skipped"
    ATTENTION = "needs attention"
    FAILED = "failed"


NO_LINE_BREAK = "\n\\ No newline at end of file\n"
LEVELS = {Status.ATTENTION: "warning", Status.FAILED: "error"}


@dataclass(frozen=True)
class Outcome:
    status: Status
    alerts: tuple[int, ...]
    detail: str
    package: str | None = None
    manifest: str | None = None
    fix: Mapping[str, object] = field(default_factory=dict)

    def __str__(self) -> str:
        numbers = ", ".join(f"#{number}" for number in self.alerts)
        alerts = f"alert{'s' if len(self.alerts) > 1 else ''} {numbers}"
        subject = f"{self.package} in {self.manifest} ({alerts})" if self.package else alerts
        return f"{self.status}: {subject}: {self.detail}"


def outcome(
    status: Status, target: Target, detail: str, fix: Mapping[str, object] | None = None
) -> Outcome:
    numbers = tuple(alert.number for alert in target.alerts)
    return Outcome(status, numbers, detail, target.package, target.manifest, fix or {})


class Log:
    def __init__(self, stream: TextIO, *, annotate: bool) -> None:
        self._stream = stream
        self._annotate = annotate

    def write(self, text: str, level: str | None = None) -> None:
        visible = "".join(
            letter if letter.isprintable() or letter == "\n" else " " for letter in text
        ).replace("##[", "# #[")
        if level and self._annotate:
            message = visible.replace("%", "%25").replace("\n", "%0A")
            self._stream.write(f"::{level}::{message}\n")
        else:
            self._stream.write(visible.replace("\n", "\n| ") + "\n")

    def write_all(self, outcomes: Iterable[Outcome]) -> None:
        for entry in outcomes:
            self.write(str(entry), LEVELS.get(entry.status))


def as_json(repository: str, outcomes: Iterable[Outcome]) -> str:
    listed = list(outcomes)

    def entries(*wanted: Status) -> list[dict[str, object]]:
        return [
            {
                "alerts": list(entry.alerts),
                "manifest": entry.manifest,
                "package": entry.package,
                **(entry.fix or {"reason": entry.detail}),
            }
            for entry in listed
            if entry.status in wanted
        ]

    report = {
        "dry_run": True,
        "failed": entries(Status.FAILED),
        "fixes": entries(Status.PLANNED),
        "repository": repository,
        "skipped": entries(Status.SKIPPED, Status.ATTENTION),
    }
    return json.dumps(report, indent=2, sort_keys=True).replace("##[", "\\u0023#[")


def difference(path: str, old: str, new: str) -> str:
    lines = unified_diff(list(StringIO(old)), list(StringIO(new)), f"a/{path}", f"b/{path}")
    return "".join(line if line.endswith("\n") else f"{line}{NO_LINE_BREAK}" for line in lines)
