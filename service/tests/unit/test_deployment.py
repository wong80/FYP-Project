import json
import re
import shlex
from pathlib import Path
from typing import Any

import pytest
import yaml

from chiller_forecast.cli import build_parser
from chiller_forecast.config import Guardrails

ROOT = Path(__file__).resolve().parents[3]
COMPOSE_TEXT = (ROOT / "docker-compose.yml").read_text("utf-8")
COMPOSE = yaml.safe_load(COMPOSE_TEXT)
SERVICES: dict[str, dict[str, Any]] = COMPOSE["services"]
CRONTAB = (ROOT / "service" / "crontab").read_text("utf-8")
DOCKERFILE = (ROOT / "service" / "Dockerfile").read_text("utf-8")
RELEASE = re.compile(r":v?\d+\.\d+[\w.-]*$")


def jobs() -> dict[str, list[str]]:
    lines = [line for line in CRONTAB.splitlines() if line and "=" not in line.split()[0]]
    found = {}
    for line in lines:
        *when, program, arguments = line.split(maxsplit=6)
        assert program == "chiller"
        found[build_parser().parse_args(shlex.split(arguments)).command] = when
    return found


def texts(value: object) -> list[str]:
    if isinstance(value, dict):
        return [text for item in value.values() for text in texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in texts(item)]
    return [str(value)]


def test_scheduled_jobs_are_real_commands_in_malaysian_time() -> None:
    assert CRONTAB.startswith("CRON_TZ=Asia/Kuala_Lumpur\n")
    assert set(jobs()) == {"ingest-firebase", "score", "train"}


@pytest.mark.proves("ADR-0004")
def test_readings_are_fetched_before_the_coming_hour_is_forecast() -> None:
    ingest, score = jobs()["ingest-firebase"], jobs()["score"]
    assert ingest[1:] == score[1:] == ["*"] * 4
    assert 0 < int(ingest[0]) < int(score[0]) < 60


@pytest.mark.proves("T4")
def test_training_is_scheduled_weekly_at_night() -> None:
    minute, hour, day, month, weekday = jobs()["train"]
    assert (day, month, weekday) == ("*", "*", "0")
    assert int(hour) < 6
    assert int(minute) not in {int(jobs()[name][0]) for name in ("ingest-firebase", "score")}


@pytest.mark.proves("T6")
def test_training_cannot_starve_the_database() -> None:
    limits = SERVICES["scheduler"]["deploy"]["resources"]["limits"]
    assert float(limits["cpus"]) <= 2
    assert re.fullmatch(r"[1-4]g", limits["memory"])


def test_only_the_dashboard_can_be_reached_from_other_machines() -> None:
    ports = {name: service.get("ports", []) for name, service in SERVICES.items()}
    exposed = {
        name for name, open_ports in ports.items() if any("127.0.0.1" not in p for p in open_ports)
    }
    assert exposed == {"grafana"}
    assert ports["db"] == []


def test_passwords_never_appear_in_an_address_or_on_a_command_line() -> None:
    for name, service in SERVICES.items():
        for key in ("command", "entrypoint"):
            assert not any("PASSWORD" in text for text in texts(service.get(key))), name
        for variable, value in service["environment"].items():
            assert "PASSWORD" not in str(value) or "://" not in str(value), variable


def test_the_example_settings_are_exactly_the_ones_the_stack_reads() -> None:
    used = set(re.findall(r"\$\{(\w+)", COMPOSE_TEXT))
    lines = (ROOT / ".env.example").read_text("utf-8").splitlines()
    assert {line.split("=")[0] for line in lines if line} == used


def test_nothing_starts_with_a_forgotten_password() -> None:
    passwords = set(re.findall(r"\$\{(\w*PASSWORD)([^}]*)\}", COMPOSE_TEXT))
    assert {name for name, _ in passwords} == {
        "POSTGRES_PASSWORD",
        "GRAFANA_DB_PASSWORD",
        "GRAFANA_ADMIN_PASSWORD",
    }
    assert all(rule.startswith(":?") for _, rule in passwords)


def test_images_are_pinned_to_a_release() -> None:
    composed = {s["image"] for s in SERVICES.values() if s["image"] != "chiller-forecast:local"}
    stages = set(re.findall(r"^FROM (?:\S+ )?\S+ AS (\S+)", DOCKERFILE, re.MULTILINE))
    built_from = set(re.findall(r"^FROM (?:--\S+ )?(\S+)", DOCKERFILE, re.MULTILINE))
    built_from |= set(re.findall(r"--from=(\S+)", DOCKERFILE))
    external = {name for name in built_from - stages - {"scratch"} if "$" not in name}
    assert len(external) >= 3
    for image in composed | external:
        assert RELEASE.search(image), image


def test_every_download_in_the_image_is_checked() -> None:
    downloads = re.findall(r"^ADD (.*https://.*)$", DOCKERFILE, re.MULTILINE)
    assert len(downloads) == 2
    assert all(re.search(r"--checksum=sha256:[0-9a-f]{64} ", line) for line in downloads)
    assert "curl" not in DOCKERFILE


def test_the_image_uses_the_locked_libraries_and_an_ordinary_user() -> None:
    assert "uv sync --locked" in DOCKERFILE
    assert re.search(r"^USER (?!root)\w+$", DOCKERFILE, re.MULTILINE)


def test_long_running_containers_come_back_and_wait_for_what_they_need() -> None:
    assert SERVICES["init"]["restart"] == "no"
    for name in ("db", "mlflow", "scheduler", "grafana"):
        assert SERVICES[name]["restart"] == "unless-stopped"
    assert SERVICES["scheduler"]["depends_on"] == {
        "init": {"condition": "service_completed_successfully"},
        "mlflow": {"condition": "service_healthy"},
    }
    for name in ("db", "mlflow", "grafana"):
        assert "healthcheck" in SERVICES[name]


def test_an_existing_deployment_keeps_its_data() -> None:
    assert set(COMPOSE["volumes"]) == {"db-data", "mlflow-artifacts", "grafana-data"}
    assert SERVICES["db"]["volumes"][0] == "db-data:/var/lib/postgresql/data"
    assert SERVICES["db"]["image"].endswith("-pg16")
    assert SERVICES["db"]["environment"]["POSTGRES_DB"] == "chiller"


def test_the_committed_service_account_is_only_a_placeholder() -> None:
    account = ROOT / "deploy" / "firebase-service-account.placeholder.json"
    assert json.loads(account.read_text("utf-8")) == {}


def test_files_used_inside_containers_keep_unix_line_endings_on_windows() -> None:
    assert "* text=auto eol=lf" in (ROOT / ".gitattributes").read_text("utf-8").splitlines()
    for path in [ROOT / "service" / "crontab", *(ROOT / "deploy" / "db-init").iterdir()]:
        assert b"\r" not in path.read_bytes()


@pytest.mark.proves("M4")
def test_the_dashboard_turns_red_exactly_when_forecasts_fall_back() -> None:
    folder = ROOT / "deploy" / "grafana" / "dashboards"
    board = json.loads((folder / "chiller-forecast.json").read_text("utf-8"))
    [panel] = [panel for panel in board["panels"] if panel["title"] == "Latest reading"]
    red = panel["fieldConfig"]["defaults"]["thresholds"]["steps"][-1]["value"]
    assert red == (Guardrails.load().scoring.max_delay_hours + 1) * 3600
