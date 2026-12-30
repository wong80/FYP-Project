import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
import pytest

from chiller_forecast import cli
from chiller_forecast.adapters.database import Database, migrations
from chiller_forecast.domain.clock import HOUR, now_local
from chiller_forecast.domain.columns import INDEX
from service.tests.fake_firebase import FakeFirebase
from service.tests.support import make_readings

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "samples"
SETTINGS = (
    "DATABASE_URL",
    "MLFLOW_TRACKING_URI",
    "MODEL_NAME",
    "GIT_SHA",
    "GUARDRAILS_PATH",
    "FIREBASE_DB_URL",
    "FIREBASE_UID",
    "GOOGLE_APPLICATION_CREDENTIALS",
)


class Shell:
    def __init__(self, capsys: pytest.CaptureFixture[str]) -> None:
        self.capsys = capsys

    def __call__(self, *arguments: str) -> tuple[int, dict[str, Any]]:
        code = cli.main(arguments)
        output = self.capsys.readouterr().out
        answer = json.loads(output, parse_constant=pytest.fail)
        assert output.count("\n") == 1
        return code, answer


@pytest.fixture
def shell(
    empty_database_url: str,
    registry_template: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Shell:
    registry = tmp_path / "mlflow.db"
    shutil.copy(registry_template, registry)
    monkeypatch.chdir(tmp_path)
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", empty_database_url)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{registry.as_posix()}")
    return Shell(capsys)


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    newest = now_local().floor(HOUR)
    hours = 24 * 105
    readings = make_readings(hours, start=str(newest - (hours - 1) * HOUR), weather_kw=60)
    path = tmp_path / "export.xlsx"
    readings.reset_index(names=INDEX).to_excel(path, index=False)
    return path


def test_the_whole_story_of_an_operator(shell: Shell, workbook: Path) -> None:
    assert shell("migrate") == (0, {"applied": [migration.name for migration in migrations()]})
    assert shell("migrate") == (0, {"applied": []})

    code, summary = shell("ingest-excel", str(workbook))
    assert (code, summary["source"], summary["clean"]) == (0, "building_meter", 24 * 105)

    code, outcome = shell("train")
    assert (code, outcome["status"], outcome["version"]) == (0, "promoted", "1")

    code, forecast = shell("score")
    assert (code, forecast["role"], forecast["version"]) == (0, "champion", "1")
    assert forecast["target"] == (now_local().floor(HOUR) + HOUR).isoformat()

    code, report = shell("status")
    assert (code, report["champion"]["version"]) == (0, "1")

    end = now_local().floor(HOUR)
    code, replayed = shell("replay", "--start", str(end - 24 * HOUR), "--end", str(end))
    assert (code, replayed["forecasts"]) == (0, 24)
    code, nothing = shell("replay", "--start", str(end), "--end", str(end - 24 * HOUR))
    assert (code, nothing["forecasts"]) == (3, 0)

    code, rebuilt = shell("reproduce")
    assert (code, rebuilt["reproduced"]) == (0, True)

    code, second = shell("train", "--force")
    assert (code, second["status"], second["version"]) == (3, "rejected", "2")

    code, promotion = shell("promote", "2", "--reason", "comparison")
    assert (code, promotion) == (0, {"champion": "2", "previous_champion": "1"})

    code, skipped = shell("train")
    assert (code, skipped["status"]) == (0, "skipped")


def test_a_model_that_cannot_be_rebuilt_is_a_no_for_scripts(
    shell: Shell, workbook: Path, empty_database_url: str
) -> None:
    for command in (["migrate"], ["ingest-excel", str(workbook)], ["train"]):
        shell(*command)
    with psycopg.connect(empty_database_url) as connection:
        connection.execute('UPDATE readings SET "activePowerT" = 1')
    code, answer = shell("reproduce", "--version", "1")
    assert (code, answer["reproduced"]) == (3, False)


def test_the_firebase_feed_is_skipped_until_it_is_configured(shell: Shell) -> None:
    code, answer = shell("ingest-firebase")
    assert code == 0
    assert answer["status"] == "skipped"
    assert "FIREBASE_DB_URL" in answer["reason"]


def test_the_firebase_feed_continues_where_it_stopped(
    shell: Shell, firebase: FakeFirebase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    [reading, _] = json.loads((CONTRACTS / "three-phase.json").read_text("utf-8")).values()
    start = now_local().floor(HOUR) - 100 * HOUR

    def minutes(first: pd.Timestamp, hours: int) -> dict[str, Any]:
        times = pd.date_range(first, periods=60 * hours, freq="min", tz="Asia/Kuala_Lumpur")
        return {
            str(int(at.timestamp())): reading
            | {"timestamp": at.isoformat(), "power1": reading["power1"] * (1 - at.hour / 100)}
            for at in times
        }

    account = firebase.write_account(tmp_path / "key.json")
    monkeypatch.setenv("FIREBASE_DB_URL", firebase.url)
    monkeypatch.setenv("FIREBASE_UID", "device-1")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(account))
    shell("migrate")

    firebase.readings = minutes(start, 60)
    code, first = shell("ingest-firebase")
    assert (code, first["source"], first["received"], first["clean"]) == (0, "esp32", 60, 60)

    firebase.readings |= minutes(start + 60 * HOUR, 5)
    code, second = shell("ingest-firebase")
    assert (code, second["received"], second["clean"]) == (0, 5 + 48 + 1, 5)


def test_an_sd_card_fills_the_gap_an_outage_left(
    shell: Shell, tmp_path: Path, empty_database_url: str
) -> None:
    header, row, *_ = (CONTRACTS / "sd-log.csv").read_text("utf-8").splitlines()
    values = row.split(",", 2)[2]
    times = pd.date_range("2026-03-02 09:00", periods=120, freq="min")
    lines = [f"{n},{at.isoformat()}+08:00,{values}" for n, at in enumerate(times)]
    log = tmp_path / "readings.csv"
    log.write_text("\n".join([header, *lines]) + "\n", encoding="utf-8")
    shell("migrate")
    code, summary = shell("ingest-sd-log", str(log))
    assert (code, summary["source"], summary["clean"]) == (0, "esp32", 2)
    with Database(empty_database_url).begin() as store:
        assert store.newest_reading("esp32") == pd.Timestamp("2026-03-02 10:00")


@pytest.mark.parametrize(
    ("settings", "arguments", "error"),
    [
        ({"DATABASE_URL": ""}, ["status"], "DATABASE_URL"),
        ({"DATABASE_URL": "postgresql://127.0.0.1:9/x"}, ["migrate"], "OperationalError"),
        ({"GUARDRAILS_PATH": "missing.yaml"}, ["train"], "missing.yaml"),
        ({}, ["ingest-excel", "missing.xlsx"], "missing.xlsx"),
        ({}, ["ingest-excel", "missing.xlsx", "--source", "typo"], "typo"),
        ({}, ["promote", "7"], "no version 7"),
    ],
)
def test_failures_are_explained_on_one_line_with_exit_code_1(
    shell: Shell,
    monkeypatch: pytest.MonkeyPatch,
    settings: dict[str, str],
    arguments: list[str],
    error: str,
) -> None:
    shell("migrate")
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    code, answer = shell(*arguments)
    assert code == 1
    assert answer["status"] == "failed"
    assert error in answer["error"]


@pytest.mark.parametrize(
    ("name", "content", "arguments"),
    [
        ("export.xls", bytes.fromhex("D0CF11E0A1B11AE1") + bytes(600), ["ingest-excel", "FILE"]),
        ("half-copied.xlsx", b"PK\x03\x04" + bytes(600), ["ingest-excel", "FILE"]),
        ("trial.yaml", b"training:\n\tauto_promote: true\n", ["--guardrails", "FILE", "status"]),
    ],
)
def test_a_file_nobody_can_read_is_answered_like_any_other_failure(
    shell: Shell, tmp_path: Path, name: str, content: bytes, arguments: list[str]
) -> None:
    shell("migrate")
    (tmp_path / name).write_bytes(content)
    code, answer = shell(*[name if word == "FILE" else word for word in arguments])
    assert (code, answer["status"]) == (1, "failed")


@pytest.mark.proves("ADR-0006")
def test_a_guardrails_file_changes_the_packaged_values(
    shell: Shell, workbook: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    strict, impossible = tmp_path / "strict.yaml", tmp_path / "impossible.yaml"
    strict.write_text("gates: {min_r2: 0.99999}\n", encoding="utf-8")
    impossible.write_text("training: {min_training_hours: 9999}\n", encoding="utf-8")
    shell("migrate")
    shell("ingest-excel", str(workbook))
    monkeypatch.setenv("GUARDRAILS_PATH", str(impossible))
    assert "need 9999" in shell("train")[1]["reason"]
    code, outcome = shell("--guardrails", str(strict), "train")
    assert (code, outcome["reason"]) == (3, "failed G3")


def test_the_installed_command_writes_logs_and_answers_to_different_streams(
    shell: Shell, workbook: Path
) -> None:
    shell("migrate")
    chiller = shutil.which("chiller", path=str(Path(sys.executable).parent))
    assert chiller is not None
    result = subprocess.run(
        [chiller, "ingest-excel", str(workbook)], capture_output=True, text=True, check=True
    )
    assert json.loads(result.stdout)["clean"] == 24 * 105
    assert "ingested" in result.stderr


def test_accuracy_can_be_measured_without_a_database(
    shell: Shell, workbook: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL")
    code, answer = shell("backtest", str(workbook), "--windows", "1")
    assert code == 0
    [window] = answer["windows"]
    assert window["model_mae"]["0"] < window["naive_mae"]
