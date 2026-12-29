import shutil
import subprocess
import tempfile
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
INCLUDE_FLAGS = (f"-I{platformio_project.SOURCES}", f"-I{ARDUINO}")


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
    shared: list[Path] = field(default_factory=list)
    boards: dict[tuple[str | None, ...], Board] = field(default_factory=dict)

    def flash(self, environment: str, *flags: str, secrets: str | None = None) -> Board:
        key = (environment, *flags, secrets)
        if key not in self.boards:
            self.boards[key] = self.compile(environment, flags, secrets)
        return self.boards[key]

    def compile(self, environment: str, flags: tuple[str, ...], secrets: str | None) -> Board:
        folder = Path(tempfile.mkdtemp(prefix=f"{environment} ", dir=self.folder))
        include = folder / "include"
        include.mkdir()
        for name in ("pins.h", "secrets.example.h"):
            shutil.copyfile(INCLUDE / name, include / name)
        if secrets is not None:
            (include / "secrets.h").write_text(secrets, encoding="utf-8")
        inputs = [*platformio_project.sources(environment), *self.shared_objects()]
        definitions = platformio_project.definitions(environment)
        program = compile_cpp(
            inputs, folder / "device", *definitions, *flags, f"-I{include}", *INCLUDE_FLAGS
        )
        return Board(program)

    def shared_objects(self) -> list[Path]:
        if not self.shared:
            sources = [ARDUINO / "board.cpp", *library_sources()]
            self.shared = compile_objects(sources, self.folder / "shared objects", *INCLUDE_FLAGS)
        return self.shared
