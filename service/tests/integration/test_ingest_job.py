from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import psycopg
import pytest

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.store import Store
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.columns import ENERGY, TARGET
from chiller_forecast.domain.validation import BatchRejectedError
from chiller_forecast.jobs.ingest import IngestSummary, ingest
from service.tests.support import make_readings, with_power

SOURCE = "building_meter"
LATER = pd.Timestamp("2030-01-01")


def run(
    database: Database,
    frame: pd.DataFrame,
    guardrails: Guardrails,
    now: pd.Timestamp = LATER,
) -> IngestSummary:
    return ingest(database, SOURCE, lambda: frame, now=now, config=guardrails.validation)


def stored(database: Database) -> pd.DataFrame:
    with database.begin() as store:
        return store.readings(SOURCE)


def quarantined(database: Database) -> list[tuple[object, ...]]:
    with psycopg.connect(database.url) as connection:
        return connection.execute("SELECT id, reason FROM quarantine ORDER BY id").fetchall()


def runs(database: Database) -> list[tuple[object, ...]]:
    with psycopg.connect(database.url) as connection:
        return connection.execute(
            "SELECT status, rows_received, rows_new, rows_clean, rows_quarantined, gap_hours, "
            "message, finished_at IS NOT NULL FROM ingest_runs ORDER BY id"
        ).fetchall()


def test_good_rows_are_stored_and_bad_rows_kept_for_review(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    bad, missing = readings.index[40], readings.index[60:63]
    readings.loc[bad, TARGET] += 50
    summary = run(database, readings.drop(missing), guardrails)
    received = len(readings) - 3
    assert summary == IngestSummary(SOURCE, received, received, received - 1, 1, 4, 0)
    assert bad not in stored(database).index
    assert quarantined(database) == [(1, "phase_sum_mismatch")]
    assert runs(database) == [("ok", received, received, received - 1, 1, 4, None, True)]


@pytest.mark.parametrize("unit", ["s", "ms", "us", "ns"])
def test_ingesting_the_same_file_again_changes_nothing(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails, unit: str
) -> None:
    readings.loc[readings.index[40], TARGET] += 50
    readings = readings.set_axis(readings.index.as_unit(unit))
    run(database, readings, guardrails)
    before = stored(database)
    again = run(database, readings, guardrails)
    assert (again.received, again.new, again.clean, again.quarantined) == (len(readings), 0, 0, 0)
    pd.testing.assert_frame_equal(stored(database), before)
    assert len(quarantined(database)) == 1


@pytest.mark.proves("D2")
def test_a_wrong_clock_does_not_block_the_real_reading_that_comes_later(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    now, at = readings.index[10], readings.index[[50]]
    from_the_future = readings.iloc[[10]].set_axis(at)
    assert run(database, from_the_future, guardrails, now).quarantined == 1
    assert run(database, from_the_future, guardrails, now).new == 0
    assert run(database, readings.loc[at], guardrails).clean == 1
    pd.testing.assert_frame_equal(stored(database), readings.loc[at], check_freq=False)


def test_a_reviewed_row_does_not_come_back(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    readings.loc[readings.index[40], TARGET] += 50
    run(database, readings, guardrails)
    with psycopg.connect(database.url) as connection:
        connection.execute("UPDATE quarantine SET reviewed = true")
    assert run(database, readings, guardrails).new == 0
    assert quarantined(database) == [(1, "phase_sum_mismatch")]


def test_corrected_values_are_accepted_without_a_review(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    wrong = readings.copy()
    wrong.loc[readings.index[40], TARGET] += 50
    assert run(database, wrong, guardrails).quarantined == 1
    assert run(database, readings, guardrails).clean == 1
    pd.testing.assert_frame_equal(stored(database), readings, check_freq=False)


@pytest.mark.proves("D2")
def test_a_corrected_export_settles_a_contradiction(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    at = readings.index[[40]]
    other = readings.loc[at].assign(voltageA=lambda frame: frame.voltageA + 1)
    third = readings.loc[at].assign(voltageA=lambda frame: frame.voltageA + 2)
    contradicting = pd.concat([readings, other])
    assert run(database, contradicting, guardrails).quarantined == 2
    assert run(database, contradicting, guardrails).new == 0
    assert run(database, pd.concat([readings, third]), guardrails).quarantined == 2
    assert run(database, readings, guardrails).clean == 1
    pd.testing.assert_frame_equal(stored(database), readings, check_freq=False)


@pytest.mark.proves("D6")
def test_later_readings_are_compared_with_the_corrected_one(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    wrong = readings.iloc[:101].copy()
    wrong.loc[readings.index[100], ["voltageA", ENERGY]] = [0.0, 9_999_999.0]
    assert run(database, wrong, guardrails).quarantined == 1
    assert run(database, readings.iloc[:101], guardrails).clean == 1
    assert run(database, readings.iloc[101:], guardrails).quarantined == 0


@pytest.mark.proves("D6", "D9")
def test_an_export_after_a_forgotten_month_is_compared_with_the_last_stored_reading(
    database: Database, guardrails: Guardrails
) -> None:
    quarter = make_readings(24 * 90, start="2026-01-01")
    january, march = quarter.loc["2026-01"], quarter.loc["2026-03"].copy()
    march.iloc[0, march.columns.get_loc(ENERGY)] = january[ENERGY].iloc[-1] - 1
    run(database, january, guardrails)
    summary = run(database, march, guardrails)
    assert quarantined(database) == [(1, "energy_counter_decreased")]
    assert summary.gap_hours == 24 * 28 + 1


def test_a_row_removed_from_the_quarantine_is_checked_again(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    at = readings.index[[40]]
    readings.loc[at, TARGET] += 3
    run(database, readings.loc[at], guardrails)
    relaxed = guardrails.validation.model_copy(update={"phase_sum_tolerance_kw": 5.0})
    changed = guardrails.model_copy(update={"validation": relaxed})
    assert run(database, readings.loc[at], changed).new == 0
    with psycopg.connect(database.url) as connection:
        connection.execute("DELETE FROM quarantine")
    assert run(database, readings.loc[at], changed).clean == 1


@pytest.mark.proves("D1", "M6")
def test_a_refused_file_is_recorded(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    with pytest.raises(BatchRejectedError):
        run(database, readings.drop(columns=["voltageA"]), guardrails)
    [(status, *_, message, finished)] = runs(database)
    assert (status, finished) == ("rejected", True)
    assert "voltageA" in str(message)


@pytest.mark.proves("M6")
def test_a_source_that_cannot_be_reached_is_recorded(
    database: Database, guardrails: Guardrails
) -> None:
    def unreachable() -> pd.DataFrame:
        raise ConnectionError("firebase did not answer")

    with pytest.raises(ConnectionError):
        ingest(database, SOURCE, unreachable, now=LATER, config=guardrails.validation)
    [(status, *_, message, finished)] = runs(database)
    assert (status, message, finished) == (
        "failed",
        "ConnectionError: firebase did not answer",
        True,
    )


def test_a_crash_halfway_stores_nothing(
    database: Database,
    readings: pd.DataFrame,
    guardrails: Guardrails,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def crash(*_: object) -> int:
        raise RuntimeError("disk full")

    monkeypatch.setattr(Store, "add_flags", crash)
    with pytest.raises(RuntimeError, match="disk full"):
        run(database, readings, guardrails)
    assert stored(database).empty
    assert runs(database)[0][0] == "failed"


def test_two_ingests_at_the_same_time_do_not_duplicate_anything(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    readings.loc[readings.index[40], TARGET] += 50
    with ThreadPoolExecutor(3) as pool:
        summaries = list(pool.map(lambda _: run(database, readings, guardrails), range(3)))
    assert sorted(summary.new for summary in summaries) == [0, 0, len(readings)]
    assert len(quarantined(database)) == 1


@pytest.mark.proves("D6", "D7")
def test_ingesting_hour_by_hour_equals_ingesting_at_once(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    frame = with_power(readings, readings.index[110:125], 111.0).iloc[90:140].copy()
    frame.iloc[30:, frame.columns.get_loc(ENERGY)] -= 2_000_000
    run(database, readings.iloc[:90], guardrails)
    for at in frame.index:
        run(database, frame.loc[[at]], guardrails, now=at + HOUR)
    kept = stored(database).loc[frame.index[0] :]
    unseen = guardrails.validation.stuck_run_hours - 1
    lost = {*readings.index[110 + unseen : 125], frame.index[30]}
    assert set(frame.index) - set(kept.index) == lost


def test_an_empty_download_is_a_successful_run(
    database: Database, readings: pd.DataFrame, guardrails: Guardrails
) -> None:
    summary = run(database, readings.iloc[:0], guardrails)
    assert summary == IngestSummary(SOURCE, 0, 0, 0, 0, 0, 0)
    assert runs(database)[0][0] == "ok"
