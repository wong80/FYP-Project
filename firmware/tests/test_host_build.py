import subprocess
from pathlib import Path

import pytest

from firmware.tests.host_build import CompileError, compile_cpp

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
