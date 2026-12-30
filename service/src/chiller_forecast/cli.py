import argparse
import contextlib
import json
import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
import requests
from google.auth.exceptions import GoogleAuthError

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import Registry
from chiller_forecast.adapters.workbook import read_workbook
from chiller_forecast.config import Guardrails, Settings
from chiller_forecast.domain.clock import now_local
from chiller_forecast.domain.plain import to_plain
from chiller_forecast.jobs.backtest import backtest
from chiller_forecast.jobs.ingest import ingest
from chiller_forecast.jobs.promote import promote
from chiller_forecast.jobs.replay import replay
from chiller_forecast.jobs.reproduce import reproduce
from chiller_forecast.jobs.score import score
from chiller_forecast.jobs.sources import from_firebase, from_sd_card
from chiller_forecast.jobs.status import status
from chiller_forecast.jobs.train import served_delays, train

OK, FAILED, ANSWER_IS_NO = 0, 1, 3
EXPECTED_ERRORS = (
    LookupError,
    OSError,
    RuntimeError,
    ValueError,
    GoogleAuthError,
    psycopg.Error,
    requests.RequestException,
)


@dataclass(frozen=True)
class Answer:
    body: Any
    code: int = OK


@dataclass(frozen=True)
class App:
    options: argparse.Namespace

    @cached_property
    def settings(self) -> Settings:
        return Settings.from_environment()

    @cached_property
    def guardrails(self) -> Guardrails:
        return Guardrails.load(self.options.guardrails)

    @cached_property
    def database(self) -> Database:
        return Database(self.settings.database_url)

    @cached_property
    def registry(self) -> Registry:
        return Registry(self.settings.mlflow_tracking_uri, self.settings.model_name)

    def ingest(self, load: Callable[[], pd.DataFrame]) -> Answer:
        source, rules = self.options.source, self.guardrails.validation
        self.guardrails.publication_delay_hours(source)
        return Answer(ingest(self.database, source, load, now=now_local(), config=rules))


def _migrate(app: App) -> Answer:
    return Answer({"applied": app.database.migrate()})


def _ingest_excel(app: App) -> Answer:
    return app.ingest(lambda: read_workbook(app.options.path))


def _ingest_sd_log(app: App) -> Answer:
    rules = app.guardrails.firebase
    return app.ingest(lambda: from_sd_card(app.options.path, rules, now_local()))


def _ingest_firebase(app: App) -> Answer:
    firebase = app.settings.firebase
    if firebase is None:
        return Answer({"status": "skipped", "reason": "FIREBASE_DB_URL is not set"})
    database, rules, source = app.database, app.guardrails.firebase, app.options.source
    return app.ingest(lambda: from_firebase(database, source, firebase, rules, now_local()))


def _train(app: App) -> Answer:
    outcome = train(
        app.database,
        app.registry,
        app.guardrails,
        git_sha=app.settings.git_sha,
        force=app.options.force,
    )
    return Answer(outcome, ANSWER_IS_NO if outcome.status == "rejected" else OK)


def _promote(app: App) -> Answer:
    version = app.options.version
    previous = promote(app.database, app.registry, version, reason=app.options.reason)
    return Answer({"champion": version, "previous_champion": previous})


def _score(app: App) -> Answer:
    return Answer(score(app.database, app.registry, app.guardrails, now=now_local()))


def _replay(app: App) -> Answer:
    options = app.options
    outcome = replay(
        app.database,
        app.registry,
        app.guardrails,
        options.start,
        options.end,
        version=options.version,
    )
    return Answer(outcome, OK if outcome.forecasts else ANSWER_IS_NO)


def _reproduce(app: App) -> Answer:
    outcome = reproduce(app.database, app.registry, app.options.version)
    return Answer(outcome, OK if outcome.reproduced else ANSWER_IS_NO)


def _status(app: App) -> Answer:
    return Answer(status(app.database, app.registry, app.guardrails, now=now_local()))


def _backtest(app: App) -> Answer:
    readings, delays = read_workbook(app.options.path), served_delays(app.guardrails)
    windows = backtest(readings, app.guardrails, windows=app.options.windows, delays=delays)
    return Answer({"windows": windows})


COMMANDS: Mapping[str, Callable[[App], Answer]] = {
    "migrate": _migrate,
    "ingest-excel": _ingest_excel,
    "ingest-firebase": _ingest_firebase,
    "ingest-sd-log": _ingest_sd_log,
    "train": _train,
    "promote": _promote,
    "score": _score,
    "replay": _replay,
    "reproduce": _reproduce,
    "status": _status,
    "backtest": _backtest,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chiller",
        description="Hourly chiller power forecasts. Every command prints one JSON object.",
        epilog="Exit codes: 0 done, 1 failed, 2 wrong usage, 3 done and the answer is no.",
    )
    parser.add_argument(
        "--guardrails",
        type=Path,
        default=os.environ.get("GUARDRAILS_PATH") or None,
        help="YAML file with values that override the packaged ones (default: $GUARDRAILS_PATH)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log debug messages")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    commands.add_parser("migrate", help="create or upgrade the database schema")

    excel = commands.add_parser("ingest-excel", help="store hourly readings from an Excel export")
    excel.add_argument("path", type=Path)
    excel.add_argument("--source", default="building_meter")

    firebase = commands.add_parser("ingest-firebase", help="store new ESP32 readings")
    firebase.add_argument("--source", default="esp32")

    sd_log = commands.add_parser("ingest-sd-log", help="store readings from an ESP32 SD card")
    sd_log.add_argument("path", type=Path)
    sd_log.add_argument("--source", default="esp32")

    train = commands.add_parser("train", help="train a model and apply the promotion gates")
    train.add_argument("--force", action="store_true", help="train even without enough new data")

    promote = commands.add_parser("promote", help="make a model version live, or roll back to it")
    promote.add_argument("version")
    promote.add_argument("--reason", default="manual approval")

    commands.add_parser("score", help="forecast the coming hour")

    replay = commands.add_parser("replay", help="simulate live forecasts over past hours")
    replay.add_argument("--start", type=_hour, required=True)
    replay.add_argument("--end", type=_hour, required=True)
    replay.add_argument("--version", help="model version, the live one by default")

    reproduce = commands.add_parser("reproduce", help="rebuild a model and compare it")
    reproduce.add_argument("--version", help="model version, the live one by default")

    commands.add_parser("status", help="show data freshness, live model and recent runs")

    backtest = commands.add_parser("backtest", help="measure accuracy on an Excel export")
    backtest.add_argument("path", type=Path)
    backtest.add_argument("--windows", type=_count, default=6, help="number of 14-day windows")
    return parser


def command_names() -> set[str]:
    return set(COMMANDS)


def main(argv: Sequence[str] | None = None) -> int:
    options = build_parser().parse_args(argv)
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    level = logging.DEBUG if options.verbose else logging.INFO
    logging.getLogger("chiller_forecast").setLevel(level)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            answer = COMMANDS[options.command](App(options))
    except Exception as error:
        interest = logging.DEBUG if isinstance(error, EXPECTED_ERRORS) else logging.ERROR
        logging.getLogger(__name__).log(interest, "details", exc_info=True)
        answer = Answer({"status": "failed", "error": f"{type(error).__name__}: {error}"}, FAILED)
    sys.stdout.write(json.dumps(to_plain(answer.body), allow_nan=False) + "\n")
    return answer.code


def _count(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of at least 1")
    return int(text)


def _hour(text: str) -> pd.Timestamp:
    try:
        moment = pd.Timestamp(datetime.fromisoformat(text))
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a date such as 2024-11-23 or 2024-11-23T05:00"
        ) from error
    if moment.tzinfo is not None:
        raise argparse.ArgumentTypeError("give Malaysian time without a time zone")
    return moment
