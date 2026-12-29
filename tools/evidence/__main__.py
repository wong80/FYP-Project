import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from chiller_forecast.adapters.workbook import read_workbook
from chiller_forecast.config import Guardrails
from chiller_forecast.jobs.backtest import holdout_windows
from tools.evidence.compare import differences
from tools.evidence.experiments import (
    compare_forecasters,
    describe_dataset,
    describe_validation,
    error_of_packaged_plan,
    examine_first_model,
    judge_readings,
)
from tools.evidence.page import render

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "data" / "Combined.xlsx"
WINDOWS = 6
TOLERANCE = 0.02
SLOW = "mljar"


def measure() -> dict[str, Any]:
    guardrails, readings = Guardrails.load(), read_workbook(DATASET)
    clean = judge_readings(readings, guardrails).clean
    windows = holdout_windows(clean, guardrails, WINDOWS)
    with ProcessPoolExecutor(mp_context=get_context("spawn")) as pool:
        first = pool.submit(examine_first_model, clean, guardrails, windows[0])
        found = pool.map(compare_forecasters, repeat(clean), repeat(guardrails), windows)
        return {
            "dataset": {"sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest()}
            | describe_dataset(readings),
            "validation": describe_validation(readings, guardrails),
            "windows": list(found),
            "first_model": first.result(),
        }


def measure_mljar() -> dict[str, Any]:
    guardrails, readings = Guardrails.load(), read_workbook(DATASET)
    clean = judge_readings(readings, guardrails).clean
    plan = guardrails.training.model_copy(update={"trainer": SLOW})
    windows = holdout_windows(clean, guardrails, WINDOWS)
    return {"windows": [error_of_packaged_plan(clean, plan, window) for window in windows]}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="poe evidence", description="Measure every number that the documentation quotes."
    )
    parser.add_argument("--check", action="store_true", help="compare with the stored numbers")
    parser.add_argument("--with-mljar", action="store_true", help="repeat the slow comparison too")
    parser.add_argument("--folder", type=Path, default=ROOT / "docs")
    options = parser.parse_args(argv)
    path = options.folder / "evidence.json"
    stored = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    fresh = measure() | ({SLOW: measure_mljar()} if options.with_mljar else {})
    fresh = _rounded(fresh)
    kept = {SLOW: stored[SLOW]} if SLOW in stored and SLOW not in fresh else {}
    if options.check:
        return _report(differences(stored, fresh | kept, tolerance=TOLERANCE))
    _write(path, json.dumps(fresh | kept, indent=2) + "\n")
    _write(path.with_suffix(".md"), render(fresh | kept))
    return 0


def _report(problems: list[str]) -> int:
    for problem in problems:
        sys.stdout.write(f"{problem}\n")
    sys.stdout.write(f"evidence: {len(problems)} numbers changed\n")
    return 1 if problems else 0


def _rounded(value: Any) -> Any:
    if isinstance(value, dict):
        return {name: _rounded(item) for name, item in value.items()}
    if isinstance(value, list):
        return [_rounded(item) for item in value]
    return round(value, 3) if isinstance(value, float) else value


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    raise SystemExit(main())
