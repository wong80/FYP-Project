import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import psycopg
import pytest
from chiller_forecast.adapters.database import ChangedMigrationError, Database, migrations

from chiller_forecast.adapters import database as module
from chiller_forecast.domain.columns import ENERGY, INDEX, TARGET

HOUR = pd.Timedelta(hours=1)
TABLES = {
    "readings",
    "quarantine",
    "data_flags",
    "ingest_runs",
    "forecasts",
    "model_events",
    "schema_migrations",
}


def forecasts(
    index: pd.DatetimeIndex, *, role: str = "champion", kw: float = 100.0
) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "role": role,
            "model_version": "3",
            "predicted_kw": kw,
            "delay_hours": 0,
            "reason": None,
        },
        index=index,
    )


def query(url: str, text: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as connection:
        return connection.execute(text).fetchall()


@pytest.mark.proves("ADR-0007")
def test_migrating_creates_the_schema_once(empty_database_url: str) -> None:
    database = Database(empty_database_url)
    applied = database.migrate()
    assert applied == [migration.name for migration in migrations()]
    assert database.migrate() == []
    tables = query(empty_database_url, "SELECT tablename FROM pg_tables WHERE schemaname='public'")
    assert {name for (name,) in tables} == TABLES


@pytest.mark.proves("ADR-0007")
def test_two_containers_may_migrate_at_the_same_time(empty_database_url: str) -> None:
    with ThreadPoolExecutor(4) as pool:
        applied = list(pool.map(lambda _: Database(empty_database_url).migrate(), range(4)))
    assert sorted(map(len, applied)) == [0, 0, 0, len(migrations())]


@pytest.mark.proves("ADR-0007")
def test_a_failing_migration_leaves_nothing_behind(
    empty_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = module.Migration("0099_broken", "CREATE TABLE half (id int); SELECT nonsense;")
    monkeypatch.setattr(module, "migrations", lambda: [*migrations(), broken])
    with pytest.raises(psycopg.errors.UndefinedColumn):
        Database(empty_database_url).migrate()
    tables = query(empty_database_url, "SELECT tablename FROM pg_tables WHERE tablename='half'")
    assert tables == []


@pytest.mark.proves("ADR-0007")
def test_editing_an_applied_migration_is_refused(
    empty_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    Database(empty_database_url).migrate()
    first, *rest = migrations()
    edited = module.Migration(first.name, first.statements + "SELECT 1;")
    monkeypatch.setattr(module, "migrations", lambda: [edited, *rest])
    with pytest.raises(ChangedMigrationError, match=first.name):
        Database(empty_database_url).migrate()


@pytest.mark.proves("ADR-0007")
def test_hypertables_are_used_exactly_when_timescaledb_is_available(database: Database) -> None:
    available = query(
        database.url, "SELECT count(*) FROM pg_available_extensions WHERE name = 'timescaledb'"
    )
    if available == [(0,)]:
        assert "TEST_DATABASE_URL" not in os.environ
        return
    names = query(database.url, "SELECT hypertable_name FROM timescaledb_information.hypertables")
    assert {name for (name,) in names} == {"readings", "forecasts"}


def test_readings_come_back_exactly_as_stored(database: Database, readings: pd.DataFrame) -> None:
    readings.iloc[3, readings.columns.get_loc(ENERGY)] = np.nan
    with database.begin() as store:
        assert store.add_readings("esp32", readings) == len(readings)
    with database.begin() as store:
        stored = store.readings("esp32")
        assert store.newest_reading("esp32") == readings.index[-1]
        assert store.readings("building_meter").empty
        assert store.newest_reading("building_meter") is None
    pd.testing.assert_frame_equal(stored, readings, check_freq=False)


def test_a_range_includes_its_start_and_excludes_its_end(
    database: Database, readings: pd.DataFrame
) -> None:
    start, end = readings.index[10], readings.index[20]
    with database.begin() as store:
        store.add_readings("esp32", readings)
        part = store.readings("esp32", start, end)
    assert list(part.index) == list(readings.index[10:20])


def test_a_stored_reading_is_never_rewritten(database: Database, readings: pd.DataFrame) -> None:
    first, changed = readings.iloc[:10], readings.iloc[:15].assign(activePowerT=1.0)
    with database.begin() as store:
        store.add_readings("esp32", first)
    with database.begin() as store:
        assert store.add_readings("esp32", changed) == 5
        stored = store.readings("esp32")
    pd.testing.assert_series_equal(stored[TARGET].iloc[:10], first[TARGET], check_freq=False)


@pytest.mark.proves("T7")
def test_readings_can_be_seen_as_they_were_at_an_earlier_time(
    database: Database, readings: pd.DataFrame
) -> None:
    with database.begin() as store:
        store.add_readings("esp32", readings.drop(readings.index[5:9]))
    with database.begin() as store:
        seen_at = store.clock()
        before = store.readings("esp32")
    with database.begin() as store:
        store.add_readings("esp32", readings.iloc[5:9])
    with database.begin() as store:
        assert len(store.readings("esp32")) == len(readings)
        pd.testing.assert_frame_equal(store.readings("esp32", as_of=seen_at), before)


def test_rejected_readings_keep_their_values_and_reasons(
    database: Database, readings: pd.DataFrame
) -> None:
    rows = readings.iloc[:3].assign(reason=["stuck_sensor", "a;b", "missing_value"])
    rows.iloc[2, rows.columns.get_loc("voltageA")] = np.nan
    start, end = readings.index[0], readings.index[-1]
    with database.begin() as store:
        run = store.start_run("esp32")
        store.add_rejected("esp32", rows, run)
    with database.begin() as store:
        pd.testing.assert_frame_equal(
            store.rejected("esp32", start, end),
            readings.iloc[:3].assign(**rows[["voltageA"]]),
            check_freq=False,
        )
    reasons = query(database.url, "SELECT reason, reviewed FROM quarantine ORDER BY ts")
    assert reasons == [("stuck_sensor", False), ("a;b", False), ("missing_value", False)]


def test_reviewed_rows_can_be_left_out(database: Database, readings: pd.DataFrame) -> None:
    start, end = readings.index[0], readings.index[-1]
    with database.begin() as store:
        store.add_rejected("esp32", readings.iloc[:2].assign(reason="x"), store.start_run("esp32"))
    with psycopg.connect(database.url) as connection:
        connection.execute("UPDATE quarantine SET reviewed = true WHERE id = 1")
    with database.begin() as store:
        assert len(store.rejected("esp32", start, end)) == 2
        assert len(store.rejected("esp32", start, end, unreviewed_only=True)) == 1


def test_flags_are_stored_once(database: Database, readings: pd.DataFrame) -> None:
    flags = pd.DataFrame({INDEX: readings.index[:2], "check": "spike", "detail": "robust z 9.9"})
    for _ in range(2):
        with database.begin() as store:
            store.add_flags("esp32", flags, store.start_run("esp32"))
    assert query(database.url, "SELECT count(*) FROM data_flags") == [(2,)]


def test_an_issued_forecast_is_never_replaced(database: Database, readings: pd.DataFrame) -> None:
    index = readings.index[:3]
    with database.begin() as store:
        assert store.add_forecasts("esp32", forecasts(index[:2])) == 2
    with database.begin() as store:
        assert store.add_forecasts("esp32", forecasts(index, kw=999.0)) == 1
    rows = query(database.url, "SELECT predicted_kw FROM forecasts ORDER BY target_ts")
    assert rows == [(100.0,), (100.0,), (999.0,)]


def test_a_new_replay_replaces_the_old_one(database: Database, readings: pd.DataFrame) -> None:
    index = readings.index[:5]
    old, new = forecasts(index, role="replay"), forecasts(index[1:3], role="replay", kw=7.0)
    with database.begin() as store:
        store.add_forecasts("esp32", forecasts(index))
        assert store.replace_replay("esp32", index[0], index[4] + HOUR, old) == 5
    with database.begin() as store:
        assert store.replace_replay("esp32", index[1], index[4], new) == 2
    rows = query(
        database.url,
        "SELECT kind, count(*), sum(predicted_kw) FROM actual_vs_forecast GROUP BY 1 ORDER BY 1",
    )
    assert rows == [("live", 5, 500.0), ("replay", 4, 214.0)]


@pytest.mark.proves("ADR-0011")
def test_the_view_pairs_each_forecast_with_the_reading_and_its_kind(
    database: Database, readings: pd.DataFrame
) -> None:
    index = readings.index[:2]
    late = forecasts(index, role="fallback", kw=50.0).assign(
        delay_hours=pd.array([3, None], dtype="Int64"), reason="readings_late"
    )
    with database.begin() as store:
        store.add_readings("esp32", readings.iloc[:1])
        store.add_forecasts("esp32", late)
        store.add_forecasts("esp32", forecasts(index, role="challenger"))
    rows = query(
        database.url,
        "SELECT actual_kw, predicted_kw, error_kw, role, kind, delay_hours, reason "
        "FROM actual_vs_forecast ORDER BY ts",
    )
    actual = readings[TARGET].iloc[0]
    assert rows == [
        (actual, 50.0, actual - 50.0, "fallback", "live", 3, "readings_late"),
        (None, 50.0, None, "fallback", "live", None, "readings_late"),
    ]


def test_a_failed_transaction_stores_nothing(database: Database, readings: pd.DataFrame) -> None:
    def fail() -> None:
        with database.begin() as store:
            store.add_readings("esp32", readings)
            raise RuntimeError("power cut")

    with pytest.raises(RuntimeError, match="power cut"):
        fail()
    with database.begin() as store:
        assert store.readings("esp32").empty


def test_old_volumes_are_upgraded_in_place(empty_database_url: str, readings: pd.DataFrame) -> None:
    first = migrations()[0]
    with psycopg.connect(empty_database_url) as connection:
        connection.execute(first.statements.encode())
        connection.execute(
            "INSERT INTO forecasts (source, target_ts, role, model_version, predicted_kw) "
            "VALUES ('esp32', '2024-03-04 00:00+08', 'champion', '1', 12.5)"
        )
    database = Database(empty_database_url)
    assert database.migrate() == [migration.name for migration in migrations()]
    rows = query(database.url, "SELECT predicted_kw, kind, delay_hours FROM actual_vs_forecast")
    assert rows == [(12.5, "live", None)]


def test_events_are_kept_as_structured_data(database: Database) -> None:
    detail = {"mae": 14.4, "gates": ["G1"], "at": pd.Timestamp("2024-03-04"), "nothing": np.nan}
    with database.begin() as store:
        store.record_event("trained", "chiller-power", "3", detail)
        store.record_event("skipped", "chiller-power", None, {"reason": "too little data"})
    with database.begin() as store:
        newest, older = store.recent_events(5)
    assert (newest["event"], newest["model_version"]) == ("skipped", None)
    assert older["detail"] == {
        "mae": 14.4,
        "gates": ["G1"],
        "at": "2024-03-04T00:00:00",
        "nothing": None,
    }
