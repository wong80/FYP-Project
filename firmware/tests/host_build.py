import os
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FIRMWARE = Path(__file__).resolve().parents[1]
LIBRARY = FIRMWARE / "lib" / "telemetry" / "src"
SIMULATOR = FIRMWARE / "simulator"
WARNINGS = (
    "-Wall",
    "-Wextra",
    "-Wpedantic",
    "-Werror",
    "-Wshadow",
    "-Wconversion",
    "-Wglobal-constructors",
)
RUNTIME_CHECKS = (
    "-fsanitize=undefined",
    "-U_LIBCPP_HARDENING_MODE",
    "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE",
    "-U_LIBCPP_ASSERTION_SEMANTIC_DEFAULT",
    "-D_LIBCPP_ASSERTION_SEMANTIC_DEFAULT=_LIBCPP_ASSERTION_SEMANTIC_ENFORCE",
)


OPTIMISE = ("-std=c++17", "-O2")


class CompileError(RuntimeError):
    pass


def run_compiler(arguments: Iterable[str]) -> None:
    command = [sys.executable, "-m", "ziglang", "c++", *OPTIMISE, *WARNINGS, *RUNTIME_CHECKS]
    command += [f"-I{LIBRARY}", *arguments]
    result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=900)
    if result.returncode != 0:
        raise CompileError(result.stderr)


def library_sources() -> list[Path]:
    return sorted(LIBRARY.rglob("*.cpp"))


def probe_sources() -> list[Path]:
    return [SIMULATOR / "probe.cpp", SIMULATOR / "json_line.cpp", *library_sources()]


def simulator_sources() -> list[Path]:
    probe = SIMULATOR / "probe.cpp"
    return [*(path for path in SIMULATOR.glob("*.cpp") if path != probe), *library_sources()]


def compile_cpp(sources: Iterable[Path], output: Path, *flags: str) -> Path:
    if sys.platform == "win32" and output.suffix == "":
        output = output.with_suffix(".exe")
    run_compiler([*flags, *(str(source) for source in sources), "-o", str(output)])
    return output


def compile_objects(sources: Iterable[Path], folder: Path, *flags: str) -> list[Path]:
    folder.mkdir(exist_ok=True)

    def compile_object(source: Path) -> Path:
        result = folder / f"{source.stem}.o"
        run_compiler([*flags, "-c", str(source), "-o", str(result)])
        return result

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        return list(pool.map(compile_object, sources))
