import os
import shutil
import subprocess
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LINTER = shutil.which("lint-imports", path=sysconfig.get_path("scripts"))


def check(folder: Path) -> subprocess.CompletedProcess[str]:
    assert LINTER is not None
    places = os.pathsep.join([str(folder / "service" / "src"), str(folder)])
    return subprocess.run(
        [LINTER, "--no-cache"],
        cwd=folder,
        env=os.environ | {"PYTHONPATH": places, "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.proves("ADR-0012")
def test_the_code_respects_its_boundaries() -> None:
    result = check(ROOT)
    assert result.returncode == 0, result.stdout


@pytest.mark.proves("ADR-0012")
@pytest.mark.parametrize(
    ("module", "statement"),
    [
        ("service/src/chiller_forecast/domain/clock.py", "import requests"),
        ("service/src/chiller_forecast/domain/clock.py", "import subprocess"),
        ("service/src/chiller_forecast/domain/clock.py", "import chiller_forecast.adapters.store"),
        ("service/src/chiller_forecast/adapters/store.py", "import chiller_forecast.jobs.score"),
        ("service/src/chiller_forecast/jobs/score.py", "import chiller_forecast.cli"),
        ("service/src/chiller_forecast/config.py", "import chiller_forecast.domain.clock"),
        ("tools/policy/files.py", "import tools.mutants.changes"),
        ("tools/dependabot/plan.py", "import chiller_forecast.config"),
    ],
)
def test_a_forbidden_import_is_noticed(tmp_path: Path, module: str, statement: str) -> None:
    caches = shutil.ignore_patterns("__pycache__", "tests")
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    shutil.copytree(ROOT / "service" / "src", tmp_path / "service" / "src", ignore=caches)
    shutil.copytree(ROOT / "tools", tmp_path / "tools", ignore=caches)
    path = tmp_path / module
    path.write_text(path.read_text("utf-8") + f"\n{statement}\n", encoding="utf-8")
    result = check(tmp_path)
    assert result.returncode == 1, result.stdout
    assert "BROKEN" in result.stdout
