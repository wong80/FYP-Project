import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from tools.evidence.__main__ import main, means
from tools.evidence.compare import differences
from tools.evidence.page import render

ROOT = Path(__file__).resolve().parents[3]
STORED = ROOT / "docs" / "evidence.json"
PAGE = ROOT / "docs" / "evidence.md"
POWER_FIGURE = re.compile(r"(?<![\d.,])(\d+(?:,\d{3})*(?:\.\d+)?)\s?kW\b(?!h)")


def numbers_in(value: object) -> list[float]:
    if isinstance(value, dict):
        return [number for item in value.values() for number in numbers_in(item)]
    if isinstance(value, list):
        return [number for item in value for number in numbers_in(item)]
    return [float(value)] if isinstance(value, int | float) else []


def documents() -> list[Path]:
    return sorted([ROOT / "README.md", *(ROOT / "docs").rglob("*.md")])


def test_the_page_is_generated_from_the_stored_numbers() -> None:
    assert PAGE.read_text("utf-8") == render(json.loads(STORED.read_text("utf-8")))


@pytest.mark.parametrize("document", documents(), ids=lambda path: path.stem)
def test_every_power_figure_in_the_documentation_is_measured_or_configured(document: Path) -> None:
    evidence = json.loads(STORED.read_text("utf-8"))
    packaged = ROOT / "service" / "src" / "chiller_forecast" / "guardrails.yaml"
    known = numbers_in(evidence) + numbers_in(yaml.safe_load(packaged.read_text("utf-8")))
    for text in POWER_FIGURE.findall(document.read_text("utf-8")):
        figure = text.replace(",", "")
        decimals = len(figure.partition(".")[2])
        shown = {f"{abs(number):.{decimals}f}" for number in known}
        assert figure in shown, f"{document.name} says {text} kW, which no command produced"


def test_differences_are_named_with_both_numbers() -> None:
    stored = {"a": {"b": [1.0, 2.0]}, "text": "x", "gone": 1}
    fresh = {"a": {"b": [1.0, 2.5]}, "text": "y", "new": 1}
    assert differences(stored, fresh, tolerance=0.1) == [
        "a.b.1: stored 2.0, now 2.5",
        "gone: stored 1, now missing",
        "new: stored missing, now 1",
        "text: stored x, now y",
    ]


@pytest.mark.parametrize(("now", "count"), [(102.0, 0), (98.0, 0), (102.1, 1), (97.9, 1)])
def test_small_differences_between_computers_are_allowed(now: float, count: int) -> None:
    assert len(differences({"mae": 100.0}, {"mae": now}, tolerance=0.02)) == count


@pytest.mark.parametrize(("now", "count"), [(-0.01, 0), (0.03, 0), (0.04, 1)])
def test_a_number_near_zero_may_move_a_little(now: float, count: int) -> None:
    assert len(differences({"bias": 0.01}, {"bias": now}, tolerance=0.02)) == count


def test_counts_must_match_exactly() -> None:
    assert differences({"rows": 7822}, {"rows": 7823}, tolerance=0.02) == [
        "rows: stored 7822, now 7823"
    ]


def test_means_have_the_shape_of_a_window() -> None:
    first = {"start": "2024-11-23", "hours": 336, "naive": 20.0, "model": {"0": 15.0, "1": 17.0}}
    second = {"start": "2024-11-09", "hours": 330, "naive": 16.0, "model": {"0": 12.0, "1": 18.0}}
    assert means([first, second]) == {"naive": 18.0, "model": {"0": 13.5, "1": 17.5}}


def measured_now() -> dict[str, Any]:
    stored: dict[str, Any] = json.loads(STORED.read_text("utf-8"))
    del stored["means"]
    for window in stored["windows"]:
        del window["mljar"]
    return stored


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "evidence.json").write_bytes(STORED.read_bytes())
    return tmp_path


def test_checking_accepts_the_same_numbers_and_writes_nothing(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tools.evidence.__main__.measure", measured_now)
    assert main(["--check", "--folder", str(folder)]) == 0
    assert [path.name for path in folder.iterdir()] == ["evidence.json"]


def test_checking_fails_when_a_number_moved(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fresh = measured_now()
    fresh["dataset"]["rows"] = 1
    monkeypatch.setattr("tools.evidence.__main__.measure", lambda: fresh)
    assert main(["--check", "--folder", str(folder)]) == 1
    assert "dataset.rows: stored 7822, now 1" in capsys.readouterr().out


def test_writing_keeps_the_mljar_results_it_did_not_repeat(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tools.evidence.__main__.measure", measured_now)
    assert main(["--folder", str(folder)]) == 0
    assert (folder / "evidence.json").read_bytes() == STORED.read_bytes()
    assert (folder / "evidence.md").read_bytes() == PAGE.read_bytes()


def test_mljar_is_measured_again_on_request(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fresh = measured_now()
    errors = {window["start"]: 50.0 for window in fresh["windows"]}
    monkeypatch.setattr("tools.evidence.__main__.measure", lambda: fresh)
    monkeypatch.setattr("tools.evidence.__main__.measure_mljar", lambda: errors)
    assert main(["--with-mljar", "--folder", str(folder)]) == 0
    assert json.loads((folder / "evidence.json").read_text("utf-8"))["means"]["mljar"] == 50.0


def test_new_windows_need_a_new_mljar_result(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fresh = measured_now()
    fresh["windows"][0]["start"] = "2025-01-01"
    monkeypatch.setattr("tools.evidence.__main__.measure", lambda: fresh)
    with pytest.raises(SystemExit):
        main(["--folder", str(folder)])
    assert "2025-01-01" in capsys.readouterr().err
    assert (folder / "evidence.json").read_bytes() == STORED.read_bytes()
