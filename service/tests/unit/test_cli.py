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
    "arguments", [[], ["fly"], ["promote"], ["replay", "--start", "2024-01-01"]]
)
def test_wrong_usage_exits_with_code_2(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        cli.build_parser().parse_args(arguments)
    assert stop.value.code == 2


def test_dates_are_parsed_and_checked() -> None:
    options = cli.build_parser().parse_args(
        ["replay", "--start", "2024-11-23", "--end", "2024-12-01T05:00"]
    )
    assert str(options.start) == "2024-11-23 00:00:00"
    assert str(options.end) == "2024-12-01 05:00:00"
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["replay", "--start", "yesterday-ish", "--end", "2024-12-01"])
