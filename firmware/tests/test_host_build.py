import subprocess
from pathlib import Path

import pytest

from firmware.tests.host_build import CompileError, compile_cpp, compile_objects

OVERFLOW = """#include <cstdlib>
#include <limits>
int main(int, char** arguments) {
  const int number = std::atoi(arguments[1]);
  return number + std::numeric_limits<int>::max() == 5;
}
"""
OUT_OF_RANGE = """#include <cstdlib>
#include <vector>
int main(int, char** arguments) {
  const std::vector<int> numbers(3);
  return numbers[static_cast<std::size_t>(std::atoi(arguments[1]))];
}
"""
UNUSED = """int main() {
  int unused = 1;
}
"""
FILLED_BEFORE_MAIN = """#include <string>
extern const std::string first;
const std::string second = first + "!";
int main() { return second.size() == 1; }
"""


def write(folder: Path, text: str) -> Path:
    source = folder / "a program.cpp"
    source.write_text(text, encoding="utf-8")
    return source


@pytest.mark.proves("ADR-0009")
@pytest.mark.parametrize(("text", "harmless", "harmful"), [(OVERFLOW, 0, 1), (OUT_OF_RANGE, 2, 3)])
def test_a_program_with_undefined_behaviour_is_stopped(
    tmp_path: Path, text: str, harmless: int, harmful: int
) -> None:
    program = compile_cpp([write(tmp_path, text)], tmp_path / "program")
    assert subprocess.run([program, str(harmless)], check=False).returncode == 0
    assert subprocess.run([program, str(harmful)], check=False, capture_output=True).returncode != 0


@pytest.mark.proves("ADR-0009")
def test_a_warning_stops_the_build(tmp_path: Path) -> None:
    with pytest.raises(CompileError, match="unused"):
        compile_cpp([write(tmp_path, UNUSED)], tmp_path / "program")


def test_a_constant_that_is_filled_in_before_main_stops_the_build(tmp_path: Path) -> None:
    with pytest.raises(CompileError, match="requires a global constructor"):
        compile_objects([write(tmp_path, FILLED_BEFORE_MAIN)], tmp_path / "objects")


def test_several_sources_become_several_objects_on_windows_too(tmp_path: Path) -> None:
    sources = [tmp_path / "one.cpp", tmp_path / "two.cpp"]
    for source in sources:
        source.write_text(f"int {source.stem}() {{ return 1; }}\n", encoding="utf-8")
    objects = compile_objects(sources, tmp_path / "objects", "-target", "x86_64-windows-gnu")
    assert [path.stem for path in objects] == ["one", "two"]
