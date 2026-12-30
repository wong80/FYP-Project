import json
import logging
import sys

import pytest

from chiller_forecast import cli


def test_command_names_match_the_parser() -> None:
    names = cli.command_names()
    assert names == {
        "backtest",
        "ingest-excel",
        "ingest-firebase",
        "ingest-sd-log",
        "migrate",
        "promote",
        "replay",
        "reproduce",
        "score",
        "status",
        "train",
    }
    for name in names:
        with pytest.raises(SystemExit) as stop:
            cli.build_parser().parse_args([name, "--help"])
        assert stop.value.code == 0


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["fly"],
        ["promote"],
        ["replay", "--start", "2024-01-01"],
        ["replay", "--end", "2024-01-01"],
    ],
)
def test_wrong_usage_exits_with_code_2(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        cli.build_parser().parse_args(arguments)
    assert stop.value.code == 2


def test_text_a_library_prints_never_mixes_with_the_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def talkative(app: cli.App) -> cli.Answer:
        sys.stdout.write("View run at http://mlflow:5000\n")
        return cli.Answer({"command": app.options.command})

    monkeypatch.setitem(cli.COMMANDS, "status", talkative)
    assert cli.main(["status"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"command": "status"}
    assert "View run" in captured.err


@pytest.mark.parametrize(("flags", "explained"), [([], False), (["--verbose"], True)])
def test_an_error_is_one_line_unless_details_are_asked_for(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    explained: bool,
) -> None:
    def broken(app: cli.App) -> cli.Answer:
        logging.getLogger("chiller_forecast.jobs").info("started")
        raise RuntimeError("the meter is gone")

    monkeypatch.setitem(cli.COMMANDS, "status", broken)
    assert cli.main([*flags, "status"]) == 1
    answer = json.loads(capsys.readouterr().out)
    assert answer == {"status": "failed", "error": "RuntimeError: the meter is gone"}
    assert "started" in caplog.messages
    assert any(record.exc_info for record in caplog.records) == explained


def test_an_error_nobody_expected_is_an_answer_too_and_its_details_are_logged(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(app: cli.App) -> cli.Answer:
        raise ZeroDivisionError("nobody thought of this")

    monkeypatch.setitem(cli.COMMANDS, "status", broken)
    assert cli.main(["status"]) == 1
    answer = json.loads(capsys.readouterr().out)
    assert answer == {"status": "failed", "error": "ZeroDivisionError: nobody thought of this"}
    assert any(record.exc_info for record in caplog.records)


def test_a_backtest_covers_six_windows_unless_told_otherwise() -> None:
    parser = cli.build_parser()
    assert parser.parse_args(["backtest", "export.xlsx"]).windows == 6
    assert parser.parse_args(["backtest", "export.xlsx", "--windows", "2"]).windows == 2


@pytest.mark.parametrize("windows", ["0", "-1", "two"])
def test_a_backtest_without_a_window_is_refused(
    windows: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        cli.build_parser().parse_args(["backtest", "export.xlsx", f"--windows={windows}"])
    assert stop.value.code == 2
    assert "at least 1" in capsys.readouterr().err


def test_dates_are_parsed_and_checked() -> None:
    options = cli.build_parser().parse_args(
        ["replay", "--start", "2024-11-23", "--end", "2024-12-01T05:00"]
    )
    assert str(options.start) == "2024-11-23 00:00:00"
    assert str(options.end) == "2024-12-01 05:00:00"


@pytest.mark.parametrize(
    ("written", "reason"),
    [
        ("yesterday-ish", "is not a date such as"),
        ("now", "is not a date such as"),
        ("01/02/2026", "is not a date such as"),
        ("2024-11-23T00:00+08:00", "without a time zone"),
    ],
)
def test_a_date_that_could_mean_something_else_is_refused(
    written: str, reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["replay", "--start", written, "--end", "2026-12-01"])
    assert reason in capsys.readouterr().err
