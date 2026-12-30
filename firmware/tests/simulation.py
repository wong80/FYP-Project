import csv
import io
import json
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Report:
    lines: list[dict[str, Any]]

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [line for line in self.lines if line["kind"] == kind]

    @property
    def uploads(self) -> list[dict[str, Any]]:
        return self.of("stored")

    @property
    def database(self) -> dict[str, dict[str, Any]]:
        return {upload["key"]: json.loads(upload["value"]) for upload in self.uploads}

    @property
    def pages(self) -> list[list[str]]:
        return [page["large"] + page["small"] for page in self.of("screen")]

    @property
    def card_versions(self) -> dict[str, list[str]]:
        versions: dict[str, list[str]] = {}
        for file in self.of("file"):
            versions.setdefault(file["path"], []).append(file["content"])
        return versions

    @property
    def card(self) -> dict[str, str]:
        return {path: contents[-1] for path, contents in self.card_versions.items()}

    @property
    def readings(self) -> list[dict[str, str]]:
        return rows_of(self.card["/readings.csv"])

    @property
    def clock_errors(self) -> list[int]:
        steps = [line for line in self.lines if line["kind"] in {"boot", "measured"}]
        taken = [
            line["at"]
            for before, line in pairwise(steps)
            if before["kind"] == line["kind"] == "measured"
        ]
        rows = zip(self.readings, taken, strict=True)
        return [int(row["epoch"]) - at for row, at in rows if row["epoch"]]

    @property
    def events(self) -> list[dict[str, str]]:
        return rows_of(self.card["/events.csv"])


def rows_of(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


@dataclass(frozen=True)
class Simulator:
    program: Path
    folder: Path

    def run(self, script: str, card: Mapping[str, str] | None = None) -> Report:
        card_folder = Path(tempfile.mkdtemp(prefix="card ", dir=self.folder)) / "sd"
        if card is not None:
            card_folder.mkdir()
            for name, content in card.items():
                (card_folder / name).write_bytes(content.encode())
        result = subprocess.run(
            [str(self.program), str(card_folder)],
            input=script,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=120,
        )
        assert result.returncode == 0, result.stderr
        return Report([json.loads(line) for line in result.stdout.rstrip("\n").split("\n")])
