import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import psycopg
import pytest

from chiller_forecast.adapters.database import Database
from chiller_forecast.domain.columns import TARGET
from service.tests.support import make_readings

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = json.loads(
    (ROOT / "deploy" / "grafana" / "dashboards" / "chiller-forecast.json").read_text("utf-8")
)
PANELS = {panel["title"]: panel for panel in DASHBOARD["panels"]}
HOUR = pd.Timedelta(hours=1)
START, NOW = pd.Timestamp("2024-03-04"), pd.Timestamp("2024-03-18 10:20")


def expanded(query: str, start: pd.Timestamp, end: pd.Timestamp) -> str:
    def between(match: re.Match[str]) -> str:
        return f"{match[1]} BETWEEN {moment(start)} AND {moment(end)}"

    query = re.sub(r"\$__timeFilter\((\w+)\)", between, query)
    query = query.replace("$__timeFrom()", moment(start)).replace("$__timeTo()", moment(end))
    query = query.replace("'$source'", "'building_meter'").replace("now()", moment(NOW))
    assert "$" not in query, query
    return query


def moment(at: pd.Timestamp) -> str:
    return f"'{at.isoformat()}+08:00'::timestamptz"


def ask(
    database: Database, title: str, start: pd.Timestamp = START, end: pd.Timestamp = NOW + 2 * HOUR
) -> list[list[dict[str, Any]]]:
    answers = []
    with psycopg.connect(database.url, row_factory=psycopg.rows.dict_row) as connection:
        for target in PANELS[title]["targets"]:
            text = expanded(target["rawSql"], start, end).replace("%", "%%")
            answers.append(connection.execute(text, ()).fetchall())
    return answers


def issued(index: pd.DatetimeIndex, role: str, version: str, kilowatts: Any) -> pd.DataFrame:
    frame = pd.DataFrame({"predicted_kw": kilowatts}, index=index)
    return frame.assign(role=role, model_version=version, delay_hours=0, reason=None)


@pytest.fixture
def filled(database: Database) -> Database:
    readings = make_readings(24 * 14 + 10, start=str(START))
    power = readings[TARGET]
    hours = readings.index
    coming = pd.DatetimeIndex([NOW.floor(HOUR) + HOUR])
    with database.begin() as store:
        run = store.start_run("building_meter")
        store.add_readings("building_meter", readings.drop(hours[50:53]))
        rejected = readings.iloc[50:53].assign(reason="stuck_sensor")
        store.add_rejected("building_meter", rejected, run)
        counts = {"rows_new": len(hours), "rows_quarantined": 3, "gap_hours": 2}
        store.finish_run(run, "ok", counts)
        broken = store.start_run("building_meter")
        store.finish_run(broken, "failed", {}, "ConnectionError: no answer")
        store.add_forecasts(
            "building_meter", issued(hours[:200], "replay", "3", power.iloc[:200] + 10)
        )
        store.add_forecasts(
            "building_meter", issued(hours[200:300], "champion", "4", power.iloc[200:300] + 4)
        )
        fallback = issued(hours[300:310], "fallback", "seasonal_naive", power.iloc[300:310] - 40)
        store.add_forecasts("building_meter", fallback.assign(reason="readings_late"))
        store.add_forecasts("building_meter", issued(coming, "champion", "4", 123.0))
        metrics = {"mae": 14.4, "naive_mae": 20.2}
        store.record_event("trained", "chiller-power", "4", {"metrics": metrics})
        store.record_event("promoted", "chiller-power", "4", {"reason": "passed every gate"})
        store.record_event("skipped", "chiller-power", None, {"reason": "2 new clean hours"})
        store.record_event("failed", "chiller-power", None, {"error": "OSError: disk full"})
    return database


@pytest.mark.parametrize("title", PANELS)
def test_every_panel_works_on_an_empty_database(database: Database, title: str) -> None:
    ask(database, title)


@pytest.mark.parametrize("title", PANELS)
def test_every_panel_shows_something_and_explains_itself(filled: Database, title: str) -> None:
    assert all(rows for rows in ask(filled, title))
    assert len(PANELS[title]["description"]) > 20


def test_the_next_hour_and_the_live_model_are_shown(filled: Database) -> None:
    [[forecast]] = ask(filled, "Next hour")
    assert forecast["predicted_kw"] == 123.0
    [[model]] = ask(filled, "Live model")
    assert "4" in str(model["version"])


@pytest.mark.proves("ADR-0011")
def test_the_live_error_never_mixes_in_replayed_hours(filled: Database) -> None:
    [[shown]] = ask(filled, "Mean absolute error")
    assert shown["Live"] == pytest.approx((100 * 4 + 10 * 40) / 110)
    assert shown["Replay"] == pytest.approx(10)


@pytest.mark.proves("ADR-0011")
def test_live_replay_and_fallback_are_different_lines(filled: Database) -> None:
    lines = ask(filled, "Actual and forecast power")
    names = [next(name for name in rows[0] if name != "time") for rows in lines]
    assert names == ["Actual", "Forecast", "Same hour last week (fallback)", "Replay"]
    assert [len(rows) for rows in lines] == [14 * 24 + 10 - 3, 101, 10, 200]


@pytest.mark.proves("M1")
def test_the_rolling_error_starts_with_a_full_day_of_history(filled: Database) -> None:
    hours = make_readings(24 * 14 + 10, start=str(START)).index
    [rows] = ask(filled, "Rolling 24-hour error", start=hours[302], end=hours[305])
    first = min(rows, key=lambda row: row["time"])
    assert first["Live"] == pytest.approx((21 * 4 + 3 * 40) / 24)


@pytest.mark.proves("M1")
def test_the_rolling_error_waits_for_half_a_day_of_forecasts(filled: Database) -> None:
    hours = make_readings(24 * 14 + 10, start=str(START)).index
    [rows] = ask(filled, "Rolling 24-hour error", start=hours[0], end=hours[40])
    shown = [row["time"] for row in rows if row["Replay"] is not None]
    assert len(rows) == 41
    assert min(shown) == hours[11].tz_localize("Asia/Kuala_Lumpur")


def test_a_broken_job_is_visible(filled: Database) -> None:
    [events] = ask(filled, "Model events")
    assert "OSError: disk full" in {row["Detail"] for row in events}
    assert any("14.4" in str(row["Detail"]) for row in events)
    [runs] = ask(filled, "Ingest runs")
    assert [(run["Status"], run["Result"]) for run in runs] == [
        ("failed", "ConnectionError: no answer"),
        ("ok", "346 new, 3 refused, 2 h missing"),
    ]


def test_the_reasons_for_a_fallback_are_counted_or_said_to_be_none(filled: Database) -> None:
    [reasons] = ask(filled, "Why the fallback was used")
    assert reasons == [{"Reason": "readings_late", "Hours": 10}]
    [quiet] = ask(filled, "Why the fallback was used", end=START + 24 * HOUR)
    assert quiet == [{"Reason": "not used in this period", "Hours": 0}]


def test_rows_waiting_for_review_are_counted_and_listed(filled: Database) -> None:
    [rows] = ask(filled, "Quarantine to review")
    assert [row["Reason"] for row in rows] == ["stuck_sensor"] * 3
    assert ask(filled, "To review") == [[{"rows": 3}]]
    with psycopg.connect(filled.url) as connection:
        connection.execute("UPDATE quarantine SET reviewed = true")
    assert ask(filled, "To review") == [[{"rows": 0}]]


def test_times_are_short_enough_for_one_line(filled: Database) -> None:
    for title in ("Model events", "Ingest runs", "Quarantine to review"):
        [[row, *_]] = ask(filled, title)
        times = {name for name, value in row.items() if isinstance(value, datetime)}
        short = {
            override["matcher"]["options"]
            for override in PANELS[title]["fieldConfig"]["overrides"]
            if {"id": "unit", "value": "time:YYYY-MM-DD HH:mm"} in override["properties"]
        }
        assert times == short


def test_tile_titles_fit_and_a_link_shows_the_bundled_data() -> None:
    tiles = [panel for panel in PANELS.values() if panel["type"] == "stat"]
    assert len(tiles) == 5
    assert all(len(panel["title"]) <= 2.5 * panel["gridPos"]["w"] for panel in tiles)
    [link] = DASHBOARD["links"]
    period = parse_qs(urlsplit(link["url"]).query)
    assert period["from"] == ["2024-11-22T16:00:00.000Z"]
    assert period["to"] == ["2024-12-07T16:00:00.000Z"]


def test_panels_do_not_overlap_and_all_use_the_read_only_source() -> None:
    taken: set[tuple[int, int]] = set()
    for panel in PANELS.values():
        place = panel["gridPos"]
        cells = {
            (x, y)
            for x in range(place["x"], place["x"] + place["w"])
            for y in range(place["y"], place["y"] + place["h"])
        }
        assert not cells & taken, panel["title"]
        assert max(x for x, _ in cells) < 24
        taken |= cells
        assert panel["datasource"]["uid"] == "timescale"
