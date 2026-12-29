from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from string import Template
from typing import Any

Record = dict[str, Any]

TEMPLATE = Path(__file__).with_name("page.txt")


def render(evidence: Record) -> str:
    windows, means = evidence["windows"], evidence["means"]
    return Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        dataset=_dataset(evidence["dataset"]),
        validation=_validation(evidence["validation"], evidence["dataset"]["rows"]),
        accuracy=_accuracy(windows, means),
        recent=_recent(windows, means),
        late=_late(means),
        hidden=_hidden(means),
        trainers=_trainers(windows, means),
        first_hours=evidence["first_model"]["rows"],
        first_model=_first_model(evidence["first_model"]).removesuffix("\n"),
    )


def _dataset(facts: Record) -> str:
    [gap] = facts["gaps"]
    rows = [
        ("Rows", f"{facts['rows']:,}, one per hour"),
        ("Period", f"{facts['first']} to {facts['last']}, Malaysian time"),
        ("Missing", f"{facts['missing_hours']} hours, {gap['gap_start']} to {gap['gap_end']}"),
        (
            "Power",
            f"{facts['lowest_power_kw']:.1f} to {facts['highest_power_kw']:.1f} kW, "
            f"mean {facts['mean_power_kw']:.1f} kW",
        ),
        (
            "Current per phase",
            f"mean {facts['mean_current_a']:.0f} A, highest {facts['highest_current_a']:,.0f} A",
        ),
        ("SHA-256", f"`{facts['sha256']}`"),
    ]
    return _table(["Fact", "Value"], rows)


def _validation(facts: Record, rows: int) -> str:
    refused = [(f"Refused: `{name}`", count) for name, count in facts["quarantined"].items()]
    flagged = [(f"Kept, but flagged: `{name}`", count) for name, count in facts["flagged"].items()]
    return _table(
        ["Result", "Rows"],
        [
            ("Received", f"{rows:,}"),
            ("Accepted", f"{facts['clean_rows']:,}"),
            *refused,
            *flagged,
            ("Hours without an accepted reading", facts["missing_hours"]),
        ],
    )


def _accuracy(windows: list[Record], means: Record) -> str:
    return _by_window(
        [*windows, means],
        {
            "Same hour last week": lambda window: window["same_hour_last_week"],
            "Model": lambda window: window["own_model"]["0"],
            "Model, readings 1 h late": lambda window: window["own_model"]["1"],
            "Model, readings 2 h late": lambda window: window["own_model"]["2"],
        },
    )


def _recent(windows: list[Record], means: Record) -> str:
    return _by_window(
        [*windows, means],
        {
            "Same hour last week": lambda window: window["same_hour_last_week"],
            "Notebook inputs": lambda window: window["notebook_features"],
            "With the latest readings": lambda window: window["hidden_lags"]["0.0"]["complete"],
        },
    )


def _late(means: Record) -> str:
    rows = [
        (
            "on time" if delay == "0" else f"{delay} h late",
            f"{means['on_time_model'][delay]:.1f}",
            f"{means['own_model'][delay]:.1f}",
            f"{means['same_hour_last_week']:.1f}",
        )
        for delay in means["own_model"]
    ]
    header = ["Newest reading", "Trained for on time", "Trained for this delay"]
    return _table([*header, "Same hour last week"], rows)


def _hidden(means: Record) -> str:
    rows = [
        (f"{float(share):.0%}", f"{errors['complete']:.1f}", f"{errors['one_missing']:.1f}")
        for share, errors in means["hidden_lags"].items()
    ]
    return _table(["Hidden in training", "All readings present", "One reading missing"], rows)


def _trainers(windows: list[Record], means: Record) -> str:
    return _by_window(
        [*windows, means],
        {
            "LightGBM": lambda window: window["own_model"]["0"],
            "MLJAR": lambda window: window["mljar"],
        },
    )


def _first_model(facts: Record) -> str:
    gates = ", ".join(name for name, passed in facts["gates"].items() if passed)
    rows = [
        ("Mean absolute error", f"{facts['mae']:.1f} kW"),
        ("Same hour last week", f"{facts['naive_mae']:.1f} kW"),
        ("Root mean squared error", f"{facts['rmse']:.1f} kW"),
        ("R²", f"{facts['r2']:.3f}"),
        ("Mean error (bias)", f"{facts['bias']:+.1f} kW"),
        ("Working hours, 09:00 to 22:59", f"{facts['mae_working_hours']:.1f} kW"),
        ("Other hours", f"{facts['mae_off_hours']:.1f} kW"),
        ("Weekdays", f"{facts['mae_weekday']:.1f} kW"),
        ("Weekends", f"{facts['mae_weekend']:.1f} kW"),
        ("Gates passed", gates),
    ]
    return _table(["Measure", "Value"], rows)


def _by_window(records: list[Record], columns: dict[str, Callable[[Record], float]]) -> str:
    rows = [
        (record.get("start", "Mean"), *(f"{column(record):.1f}" for column in columns.values()))
        for record in records
    ]
    return _table(["Window starts", *columns], rows)


def _table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "".join("| " + " | ".join(map(str, cells)) + " |\n" for cells in lines)
