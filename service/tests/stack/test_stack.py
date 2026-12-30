import json
import os
import socket
import subprocess
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

from chiller_forecast.domain.clock import HOUR, now_local
from chiller_forecast.domain.columns import ENERGY, TARGET
from service.tests.support import make_readings

pytestmark = pytest.mark.stack

ROOT = Path(__file__).resolve().parents[3]
BOARD = json.loads(
    (ROOT / "deploy" / "grafana" / "dashboards" / "chiller-forecast.json").read_text("utf-8")
)
PANELS = {panel["title"]: panel for panel in BOARD["panels"]}
PASSWORDS = {
    "POSTGRES_PASSWORD": "p@ss:w/rd#1%25$x&y=z",
    "GRAFANA_DB_PASSWORD": "re@d:er/#2%",
    "GRAFANA_ADMIN_PASSWORD": "adm!n@3",
}
START, END = pd.Timestamp("2024-11-23"), pd.Timestamp("2024-12-08")
LAST_COUNTER_OF_2024 = 4_212_735
MEASURED_TRAINING = """
import resource, subprocess
subprocess.run(["chiller", "train"], check=True)
print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
"""


@dataclass(frozen=True)
class Stack:
    prefix: Sequence[str]
    environment: dict[str, str]
    grafana: str

    def compose(self, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [*self.prefix, *arguments],
            cwd=ROOT,
            env=self.environment,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0 or not check, result.stderr[-3000:]
        return result

    def chiller(self, *arguments: str) -> dict[str, Any]:
        result = self.compose("exec", "-T", "scheduler", "chiller", *arguments, check=False)
        assert result.returncode in {0, 3}, result.stdout + result.stderr[-3000:]
        answer: dict[str, Any] = json.loads(result.stdout)
        return answer

    def database(self, statement: str) -> str:
        psql = ("exec", "-T", "db", "psql", "-U", "chiller", "-tAc", statement)
        return self.compose(*psql).stdout.strip()

    def panel(self, title: str) -> list[dict[str, Any]]:
        queries = [
            target | {"rawSql": target["rawSql"].replace("$source", "building_meter")}
            for target in PANELS[title]["targets"]
        ]
        period = {
            "from": str(int(START.tz_localize("Asia/Kuala_Lumpur").timestamp() * 1000)),
            "to": str(int(END.tz_localize("Asia/Kuala_Lumpur").timestamp() * 1000)),
        }
        response = requests.post(
            f"{self.grafana}/api/ds/query", json={"queries": queries} | period, timeout=30
        )
        results = response.json().get("results", {})
        errors = [result.get("error") for result in results.values() if result.get("error")]
        assert response.status_code == 200, (title, response.text)
        assert not errors, (title, errors)
        return [frame for result in results.values() for frame in result["frames"]]


def rows_in(frame: dict[str, Any]) -> int:
    columns = frame["data"]["values"]
    return len(columns[0]) if columns else 0


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port: int = listener.getsockname()[1]
        return port


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    grafana_port = free_port()
    settings = PASSWORDS | {"GRAFANA_PORT": str(grafana_port), "MLFLOW_PORT": str(free_port())}
    env_file = tmp_path_factory.mktemp("stack") / "stack.env"
    env_file.write_text("".join(f"{k}='{v}'\n" for k, v in settings.items()), "utf-8")
    environment = {name: value for name, value in os.environ.items() if name not in settings}
    prefix = ["docker", "compose", "--project-name", "chiller-e2e", "--env-file", str(env_file)]
    running = Stack(prefix, environment, f"http://127.0.0.1:{grafana_port}")
    clean_up = ("down", "--volumes", "--remove-orphans", "--timeout", "5")
    running.compose(*clean_up)
    try:
        running.compose("up", "--detach", "--build", "--wait", "db", "mlflow", "grafana")
        running.compose("up", "--detach", "scheduler")
        yield running
    finally:
        running.compose(*clean_up)


@pytest.fixture(scope="module")
def trained(stack: Stack) -> dict[str, Any]:
    result = stack.compose("exec", "-T", "scheduler", "python", "-c", MEASURED_TRAINING)
    answer, peak_kilobytes = result.stdout.splitlines()
    stack.chiller("replay", "--start", str(START.date()), "--end", str(END.date()))
    outcome: dict[str, Any] = json.loads(answer)
    return outcome | {"peak_bytes": int(peak_kilobytes) * 1024}


@pytest.fixture(scope="module")
def recent(
    stack: Stack, trained: dict[str, Any], tmp_path_factory: pytest.TempPathFactory
) -> pd.DataFrame:
    wait_for_a_new_hour_if_one_is_near()
    start = now_local().floor(HOUR) - 24 * 15 * HOUR
    readings = make_readings(24 * 15 + 1, start=str(start))
    readings[ENERGY] += LAST_COUNTER_OF_2024
    export = tmp_path_factory.mktemp("export") / "recent.xlsx"
    readings.reset_index().to_excel(export, index=False)
    stack.compose("cp", str(export), "scheduler:/recent.xlsx")
    assert stack.chiller("ingest-excel", "/recent.xlsx")["clean"] == len(readings)
    return readings


def wait_for_a_new_hour_if_one_is_near() -> None:
    left = (now_local().ceil(HOUR) - now_local()).total_seconds()
    if left < 90:
        time.sleep(left + 1)


def test_the_history_is_loaded_on_the_first_start(stack: Stack) -> None:
    [source] = stack.chiller("status")["sources"]
    assert (source["source"], source["hours"]) == ("building_meter", 7822 - 13)
    assert source["newest"] == "2024-12-07T00:00:00"


def test_starting_again_changes_nothing(stack: Stack) -> None:
    result = stack.compose("run", "--rm", "--no-TTY", "init")
    migrated, ingested = (json.loads(line) for line in result.stdout.splitlines())
    assert migrated == {"applied": []}
    assert (ingested["received"], ingested["new"]) == (7822, 0)


def test_the_first_model_goes_live_and_can_be_rebuilt(
    stack: Stack, trained: dict[str, Any]
) -> None:
    assert (trained["status"], trained["version"]) == ("promoted", "1")
    assert trained["metrics"]["mae"] < 0.8 * trained["metrics"]["naive_mae"]
    assert stack.chiller("status")["champion"] == {"version": "1", "problem": None}
    assert stack.chiller("reproduce")["reproduced"] is True


def test_scoring_two_years_after_the_last_reading_invents_nothing(
    stack: Stack, trained: dict[str, Any]
) -> None:
    outcome = stack.chiller("score")
    assert (outcome["predicted_kw"], outcome["reason"]) == (None, "no_history")


def test_every_panel_answers_an_anonymous_visitor(stack: Stack, trained: dict[str, Any]) -> None:
    rows = {title: [rows_in(frame) for frame in stack.panel(title)] for title in PANELS}
    actual, *_, replay = rows["Actual and forecast power"]
    assert (actual, replay) == (337, 336)
    assert rows["Rolling 24-hour error"] == [336]
    assert rows["Quarantine to review"] == [13]


def test_the_coming_hour_is_forecast_once_and_shown(stack: Stack, recent: pd.DataFrame) -> None:
    issued = stack.chiller("score")
    assert (issued["role"], issued["version"], issued["reason"]) == ("champion", "1", None)
    assert issued["target"] == (recent.index[-1] + HOUR).isoformat()
    assert stack.chiller("score")["reason"] == "already_issued"
    [frame] = stack.panel("Next hour")
    assert frame["data"]["values"] == [[pytest.approx(issued["predicted_kw"])]]


@pytest.mark.proves("M4")
def test_a_stopped_model_registry_does_not_stop_the_forecasts(
    stack: Stack, recent: pd.DataFrame
) -> None:
    stack.database("DELETE FROM forecasts WHERE target_ts > now()")
    stack.compose("stop", "--timeout", "3", "mlflow")
    issued = stack.chiller("score")
    stack.compose("up", "--detach", "--wait", "mlflow")
    assert (issued["role"], issued["reason"]) == ("fallback", "registry_unavailable")
    last_week = recent.index[-1] + HOUR - 24 * 7 * HOUR
    assert issued["predicted_kw"] == pytest.approx(recent.loc[last_week, TARGET])


def test_the_dashboard_opens_without_a_login(stack: Stack) -> None:
    home = requests.get(f"{stack.grafana}/api/dashboards/home", timeout=10).json()
    assert home["redirectUri"].endswith("/chiller-power-forecast")


def test_the_dashboard_account_can_read_but_not_change_anything(stack: Stack) -> None:
    password = PASSWORDS["GRAFANA_DB_PASSWORD"]
    psql = ("exec", "-T", "-e", f"PGPASSWORD={password}", "db", "psql", "-h", "127.0.0.1")
    account = ("-U", "grafana_reader", "-d", "chiller", "-tAc")
    count = "SELECT count(*) FROM readings WHERE ts < '2025-01-01'"
    assert stack.compose(*psql, *account, count).stdout.strip() == "7809"
    attempt = stack.compose(*psql, *account, "DELETE FROM readings", check=False)
    assert "permission denied" in attempt.stderr


def test_the_scheduler_runs_jobs_as_an_ordinary_user(stack: Stack) -> None:
    stack.compose("exec", "-T", "scheduler", "supercronic", "-test", "/app/crontab")
    every_second = "echo '* * * * * * * chiller status' > /tmp/often"
    watch = f"{every_second}; timeout 8 supercronic -passthrough-logs /tmp/often; true"
    result = stack.compose("exec", "-T", "scheduler", "sh", "-c", watch)
    assert json.loads(result.stdout.splitlines()[0])["champion"]["version"] == "1"
    user = stack.compose("exec", "-T", "scheduler", "id", "-u").stdout
    assert user.strip() == "10001"


@pytest.mark.proves("T6")
def test_training_stays_far_below_its_memory_limit(stack: Stack, trained: dict[str, Any]) -> None:
    limit = json.loads(stack.compose("config", "--format", "json").stdout)
    allowed = int(limit["services"]["scheduler"]["deploy"]["resources"]["limits"]["memory"])
    assert trained["peak_bytes"] < allowed / 2


def test_two_weeks_of_data_after_a_long_silence_train_no_model(
    stack: Stack, recent: pd.DataFrame
) -> None:
    outcome = stack.chiller("train", "--force")
    assert outcome["status"] == "skipped"
    assert "clean hours before the holdout" in outcome["reason"]


def test_the_model_registry_runs_no_job_workers_nobody_uses(stack: Stack) -> None:
    processes = stack.compose("top", "mlflow").stdout
    assert "mlflow server" in processes
    assert "job" not in processes


def test_logs_show_no_crash_and_no_password(stack: Stack, trained: dict[str, Any]) -> None:
    logs = stack.compose("logs", "--no-color").stdout
    assert "Traceback" not in logs
    assert not [password for password in PASSWORDS.values() if password in logs]
