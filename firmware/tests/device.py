import contextlib
import hashlib
import json
import shutil
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from firmware.tests import platformio_project
from firmware.tests.host_build import (
    FIRMWARE,
    SIMULATOR,
    compile_cpp,
    compile_objects,
    library_sources,
)

INCLUDE = FIRMWARE / "include"
ARDUINO = SIMULATOR / "arduino"
HOST_FILES = FIRMWARE / ".host"
ARDUINO_FLAGS = (
    f"-I{platformio_project.SOURCES}",
    f"-I{ARDUINO}",
    "-Wno-global-constructors",
)


def include_folder(files: dict[str, str]) -> Path:
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    folder = HOST_FILES / f"include {digest[:12]}"
    if not folder.exists():
        HOST_FILES.mkdir(exist_ok=True)
        draft = Path(tempfile.mkdtemp(dir=HOST_FILES))
        for name, text in files.items():
            (draft / name).write_text(text, encoding="utf-8")
        with contextlib.suppress(OSError):
            draft.rename(folder)
        shutil.rmtree(draft, ignore_errors=True)
    return folder


@dataclass(frozen=True)
class Line:
    at: int
    text: str


@dataclass(frozen=True)
class BoardLog:
    lines: list[Line]

    def about(self, *beginnings: str) -> list[str]:
        return [line.text for line in self.lines if line.text.startswith(beginnings)]

    def before_setup(self) -> list[str]:
        texts = [line.text for line in self.lines]
        return texts[: texts.index("setup")]


@dataclass(frozen=True)
class Board:
    program: Path
    include: Path

    def run(self, *preparation: str, seconds: int = 0) -> BoardLog:
        result = subprocess.run(
            [str(self.program), str(seconds)],
            input="".join(f"{line}\n" for line in preparation),
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        pairs = (line.split(" ", 1) for line in result.stdout.rstrip("\n").split("\n"))
        return BoardLog([Line(int(at), text) for at, text in pairs])


@dataclass
class BoardBuilder:
    folder: Path
    boards: dict[tuple[str | None, ...], Board] = field(default_factory=dict)
    objects: dict[str, list[Path]] = field(default_factory=dict)

    def flash(self, environment: str, *flags: str, secrets: str | None = None) -> Board:
        key = (environment, *flags, secrets)
        if key not in self.boards:
            self.boards[key] = self.compile(environment, flags, secrets)
        return self.boards[key]

    def compile(self, environment: str, flags: tuple[str, ...], secrets: str | None) -> Board:
        shared = {
            name: (INCLUDE / name).read_text(encoding="utf-8")
            for name in ("pins.h", "secrets.example.h")
        }
        include = include_folder(shared | ({} if secrets is None else {"secrets.h": secrets}))
        chosen = platformio_project.sources(environment)
        drivers = [path for path in chosen if path.parent.name == "drivers"]
        inputs = [
            *(path for path in chosen if path not in drivers),
            *self.once("library", library_sources()),
            *self.once("board", [ARDUINO / "board.cpp"], *ARDUINO_FLAGS),
        ]
        for path in drivers:
            inputs += self.once(path.stem, [path], f"-I{include_folder(shared)}", *ARDUINO_FLAGS)
        definitions = platformio_project.definitions(environment)
        program = Path(tempfile.mkdtemp(prefix=f"{environment} ", dir=self.folder)) / "device"
        return Board(
            compile_cpp(inputs, program, *definitions, *flags, f"-I{include}", *ARDUINO_FLAGS),
            include,
        )

    def once(self, name: str, sources: Iterable[Path], *flags: str) -> list[Path]:
        if name not in self.objects:
            self.objects[name] = compile_objects(sources, self.folder / f"{name} objects", *flags)
        return self.objects[name]
