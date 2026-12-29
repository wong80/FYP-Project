import argparse
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path


def _hour(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a date such as 2024-11-23 or 2024-11-23T05:00"
        ) from error


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chiller",
        description="Hourly chiller power forecasts. Every command prints one JSON object.",
    )
    parser.add_argument(
        "--guardrails", type=Path, help="YAML file with values that override the packaged ones"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log debug messages")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    commands.add_parser("migrate", help="create or upgrade the database schema")

    excel = commands.add_parser("ingest-excel", help="store hourly readings from an Excel export")
    excel.add_argument("path", type=Path)
    excel.add_argument("--source", default="building_meter")

    firebase = commands.add_parser("ingest-firebase", help="store new ESP32 readings")
    firebase.add_argument("--source", default="esp32")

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
    backtest.add_argument("--windows", type=int, default=6, help="number of 14-day windows")
    return parser


def command_names() -> set[str]:
    actions = build_parser()._actions
    choices = next(a.choices for a in actions if isinstance(a, argparse._SubParsersAction))
    return set(choices)


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    raise NotImplementedError
