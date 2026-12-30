import argparse
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.mutants.changes import Mutant, mutants

SHORTEST_PATIENCE = 30.0


def tests_pass(
    root: Path, module: Path, source: str, tests: Sequence[str], patience: float | None
) -> bool:
    package = _top_package(module)
    with TemporaryDirectory(prefix="mutant-", ignore_cleanup_errors=True) as directory:
        copy = Path(directory) / package.name
        shutil.copytree(package, copy, ignore=shutil.ignore_patterns("__pycache__"))
        (copy / module.relative_to(package)).write_text(source, encoding="utf-8")
        search_path = (directory, str(root), str(root / "service" / "src"))
        copy_first = {"PYTHONPATH": os.pathsep.join(search_path), "PYTHONSAFEPATH": "1"}
        command = [
            *(sys.executable, "-m", "pytest", "-x", "-q", "-n", "0", "-p", "no:cacheprovider"),
            *("-o", f"pythonpath='{Path(directory).as_posix()}'", "-p", package.name, *tests),
        ]
        try:
            result = subprocess.run(
                command,
                cwd=root,
                env=os.environ | copy_first,
                capture_output=True,
                timeout=patience,
            )
        except subprocess.TimeoutExpired:
            return False
    return result.returncode == 0


def survivors(
    root: Path, module: Path, tests: Sequence[str], *, patience: float | None = None
) -> list[Mutant]:
    source = module.read_text(encoding="utf-8")
    started = time.monotonic()
    if not tests_pass(root, module, source, tests, None):
        raise SystemExit("these tests fail without any change, so they prove nothing")
    limit = patience or max(SHORTEST_PATIENCE, 10 * (time.monotonic() - started))
    candidates = list(mutants(source))
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        unnoticed = pool.map(
            lambda mutant: tests_pass(root, module, mutant.source, tests, limit), candidates
        )
        return [mutant for mutant, missed in zip(candidates, unnoticed, strict=True) if missed]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.mutants",
        description="Make one mistake at a time in a module and list those no test notices.",
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("module", type=Path)
    parser.add_argument("tests", nargs="+", help="test files or pytest arguments")
    options = parser.parse_args(argv)
    root = options.root.resolve()
    module = (root / options.module).resolve()
    left = survivors(root, module, options.tests)
    for mutant in left:
        place = f"{module.relative_to(root).as_posix()}:{mutant.line}"
        sys.stdout.write(f"{place}: no test noticed: {mutant.change}\n")
    total = len(list(mutants(module.read_text(encoding="utf-8"))))
    sys.stdout.write(f"{total - len(left)} of {total} mistakes noticed\n")
    return 1 if left else 0


def _top_package(module: Path) -> Path:
    package = module.parent
    while (package.parent / "__init__.py").exists():
        package = package.parent
    return package


if __name__ == "__main__":
    raise SystemExit(main())
