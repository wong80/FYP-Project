import json
import shutil
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psycopg
import pytest

from chiller_forecast.adapters.bundles import UnusableModelError
from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import (
    ModelVersion,
    Registry,
    RegistryUnavailableError,
    TrainingRecord,
)
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR, WEEK
from chiller_forecast.domain.columns import TARGET
from chiller_forecast.domain.training import Bundle, Regressor
from chiller_forecast.jobs.promote import promote
from chiller_forecast.jobs.replay import replay
from chiller_forecast.jobs.reproduce import reproduce
from chiller_forecast.jobs.score import score
from chiller_forecast.jobs.status import status
from chiller_forecast.jobs.train import TrainOutcome, train
from service.tests.support import make_readings, with_power

SOURCE = "building_meter"
HOURS = 24 * 110


@pytest.fixture(scope="module")
def history() -> pd.DataFrame:
    return make_readings(HOURS + 400, weather_kw=60)


@pytest.fixture
def filled(database: Database, history: pd.DataFrame) -> Database:
    add(database, history.iloc[:HOURS])
    return database


@pytest.fixture
def dead_registry(monkeypatch: pytest.MonkeyPatch) -> Registry:
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    return Registry("http://127.0.0.1:9", "chiller-power")


def add(database: Database, readings: pd.DataFrame, source: str = SOURCE) -> None:
    with database.begin() as store:
        store.add_readings(source, readings)


def adjusted(guardrails: Guardrails, **sections: dict[str, Any]) -> Guardrails:
    changes = {
        name: getattr(guardrails, name).model_copy(update=values)
        for name, values in sections.items()
    }
    return guardrails.model_copy(update=changes)


def events(database: Database) -> list[tuple[str, str | None]]:
    with psycopg.connect(database.url) as connection:
        return connection.execute(
            "SELECT event, model_version FROM model_events ORDER BY id"
        ).fetchall()


def forecasts(database: Database) -> list[tuple[Any, ...]]:
    with psycopg.connect(database.url) as connection:
        return connection.execute(
            "SELECT role, model_version, delay_hours, reason FROM forecasts ORDER BY role"
        ).fetchall()


def somebody_waits(database: Database) -> bool:
    with psycopg.connect(database.url) as connection:
        return bool(connection.execute("SELECT 1 FROM pg_locks WHERE NOT granted").fetchall())


def trained(
    database: Database, registry: Registry, guardrails: Guardrails, *, force: bool = False
) -> TrainOutcome:
    return train(database, registry, guardrails, git_sha="abc", force=force)


def register_a_model_of_an_older_release(registry: Registry) -> None:
    registry.client.create_registered_model(registry.model_name)
    registry.client.create_model_version(registry.model_name, source="runs:/0/model")


def lose_files(tmp_path: Path) -> None:
    shutil.rmtree(tmp_path / "artifacts")


def test_the_first_model_goes_live_when_it_passes_every_gate(
    filled: Database, registry: Registry, guardrails: Guardrails
) -> None:
    outcome = trained(filled, registry, guardrails)
    assert (outcome.status, outcome.version) == ("promoted", "1")
    champion = registry.champion()
    assert champion is not None
    assert champion.number == "1"
    assert events(filled) == [("trained", "1"), ("promoted", "1")]
    assert outcome.metrics["mae"] < 0.8 * outcome.metrics["naive_mae"]
    assert [gate["id"] for gate in outcome.gates] == ["G2", "G3", "G5", "G6"]


@pytest.mark.proves("T7")
def test_everything_needed_to_rebuild_the_model_is_recorded(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    version = registry.version("1")
    end = history.index[HOURS]
    assert version.tags["source"] == SOURCE
    assert version.tags["git_sha"] == "abc"
    assert version.tags["data_start"] == str(history.index[0])
    assert version.tags["holdout_start"] == str(end - 336 * HOUR)
    assert version.tags["data_end"] == str(end)
    assert len(version.tags["data_sha256"]) == 64
    assert "lightgbm" in version.tags["packages"]
    recorded = registry.document(version, "guardrails.yaml")
    assert recorded == guardrails.to_yaml()
    metrics = registry.client.get_run(version.run_id).data.metrics
    assert {"delay_0_mae", "delay_1_mae", "delay_2_mae", "naive_mae"} <= set(metrics)
    assert metrics["delay_0_mae"] < metrics["delay_1_mae"] < metrics["delay_2_mae"]


@pytest.mark.proves("T4")
def test_training_waits_for_a_week_of_new_readings_since_the_last_run(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    assert trained(filled, registry, guardrails).status == "skipped"
    add(filled, history.iloc[HOURS : HOURS + 167])
    outcome = trained(filled, registry, guardrails)
    assert (outcome.status, outcome.version) == ("skipped", None)
    assert "167 new" in outcome.reason
    add(filled, history.iloc[HOURS + 167 : HOURS + 168])
    second = trained(filled, registry, guardrails)
    assert second.version == "2"
    assert second.status in {"rejected", "challenger"}
    add(filled, history.iloc[HOURS + 168 : HOURS + 170])
    third = trained(filled, registry, guardrails)
    assert third.status == "skipped"
    assert "2 new" in third.reason


@pytest.mark.proves("G1")
def test_a_model_that_is_not_better_never_replaces_the_champion(
    filled: Database, registry: Registry, guardrails: Guardrails
) -> None:
    trained(filled, registry, guardrails)
    outcome = trained(filled, registry, guardrails, force=True)
    assert outcome.status == "rejected"
    assert "G1" in outcome.reason
    champion = registry.champion()
    assert champion is not None
    assert champion.number == "1"
    assert registry.challenger() is None
    assert events(filled)[-1] == ("rejected", "2")


@pytest.mark.parametrize(
    ("auto_promote", "status", "live"), [(False, "challenger", "1"), (True, "promoted", "2")]
)
def test_a_better_model_waits_for_approval_unless_configured_otherwise(
    filled: Database,
    registry: Registry,
    guardrails: Guardrails,
    auto_promote: bool,
    status: str,
    live: str,
) -> None:
    trained(filled, registry, guardrails)
    lenient = adjusted(
        guardrails,
        gates={"min_improvement": 0.0},
        training={"auto_promote": auto_promote},
    )
    assert trained(filled, registry, lenient, force=True).status == status
    champion = registry.champion()
    assert champion is not None
    assert champion.number == live


@pytest.mark.parametrize("auto_promote", [False, True])
def test_a_model_that_was_overtaken_during_its_training_waits_for_approval(
    filled: Database,
    registry: Registry,
    guardrails: Guardrails,
    monkeypatch: pytest.MonkeyPatch,
    auto_promote: bool,
) -> None:
    register = registry.register

    def register_after_another_training(bundle: Bundle, record: TrainingRecord) -> ModelVersion:
        monkeypatch.setattr(registry, "register", register)
        assert trained(filled, registry, guardrails).status == "promoted"
        return register(bundle, record)

    monkeypatch.setattr(registry, "register", register_after_another_training)
    outcome = trained(
        filled, registry, adjusted(guardrails, training={"auto_promote": auto_promote})
    )
    assert (outcome.status, outcome.version) == ("challenger", "2")
    assert "during the training" in outcome.reason
    champion = registry.champion()
    assert champion is not None
    assert champion.number == "1"


def test_a_first_model_that_fails_a_gate_does_not_go_live(
    filled: Database, registry: Registry, guardrails: Guardrails
) -> None:
    strict = adjusted(guardrails, gates={"min_r2": 0.99999})
    outcome = trained(filled, registry, strict)
    assert outcome.status == "rejected"
    assert outcome.reason == "failed G3"
    assert registry.champion() is None


@pytest.mark.proves("D10")
def test_training_is_skipped_when_the_data_is_not_good_enough(
    database: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    assert "no readings" in trained(database, registry, guardrails).reason
    add(database, history.iloc[: 24 * 60])
    assert "clean hours" in trained(database, registry, guardrails).reason
    add(database, history.iloc[24 * 60 : HOURS].drop(history.index[HOURS - 100 : HOURS - 50]))
    outcome = trained(database, registry, guardrails)
    assert outcome.status == "skipped"
    assert "holdout is 85% complete" in outcome.reason
    assert registry.newest() is None
    assert {name for name, _ in events(database)} == {"skipped"}


def test_a_model_of_an_older_release_counts_as_no_model(
    filled: Database, registry: Registry, guardrails: Guardrails
) -> None:
    registry.client.create_registered_model(registry.model_name)
    registry.client.create_model_version(registry.model_name, source="runs:/0/model")
    registry.client.set_registered_model_alias(registry.model_name, "champion", "1")
    outcome = trained(filled, registry, guardrails)
    assert (outcome.status, outcome.version) == ("promoted", "2")


def test_a_model_for_another_source_counts_as_no_model(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    add(filled, history.iloc[:HOURS], source="esp32")
    esp32 = adjusted(guardrails, training={"source": "esp32"})
    target = score(filled, registry, esp32, now=history.index[HOURS])
    assert (target.role, target.reason) == ("fallback", "champion_for_other_source")
    outcome = trained(filled, registry, esp32)
    assert (outcome.status, outcome.version) == ("promoted", "2")
    assert registry.load(registry.version("2")).delays == (1, 2)


def test_losing_the_champions_files_needs_a_person_to_approve_the_next_model(
    filled: Database, registry: Registry, guardrails: Guardrails, tmp_path: Path
) -> None:
    trained(filled, registry, guardrails)
    lose_files(tmp_path)
    outcome = trained(filled, registry, guardrails, force=True)
    assert (outcome.status, outcome.version) == ("challenger", "2")
    assert "champion" in outcome.reason


@pytest.mark.proves("M6")
def test_a_failed_training_is_recorded(
    filled: Database, dead_registry: Registry, guardrails: Guardrails
) -> None:
    with pytest.raises(RegistryUnavailableError):
        trained(filled, dead_registry, guardrails)
    assert events(filled) == [("failed", None)]


def test_forecasts_are_never_used_as_training_data(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    score(filled, registry, guardrails, now=history.index[HOURS - 1])
    replay(filled, registry, guardrails, history.index[HOURS - 100], history.index[HOURS])
    trained(filled, registry, guardrails, force=True)
    first, second = registry.version("1"), registry.version("2")
    assert first.tags["data_sha256"] == second.tags["data_sha256"]


def test_promoting_and_rolling_back_are_recorded(
    filled: Database, registry: Registry, guardrails: Guardrails
) -> None:
    for _ in range(2):
        trained(filled, registry, guardrails, force=True)
    assert promote(filled, registry, "2", reason="looks good") == "1"
    assert promote(filled, registry, "1", reason="worse at peak") == "2"
    with filled.begin() as store:
        newest = store.recent_events(1)[0]
    assert newest["event"] == "promoted"
    assert newest["detail"] == {"reason": "worse at peak", "previous_champion": "2"}


def test_a_model_that_cannot_be_used_never_replaces_the_live_one(
    filled: Database, registry: Registry, guardrails: Guardrails
) -> None:
    register_a_model_of_an_older_release(registry)
    trained(filled, registry, guardrails)
    with pytest.raises(UnusableModelError, match="older release"):
        promote(filled, registry, "1", reason="back to what we had")
    champion = registry.champion()
    assert champion is not None
    assert champion.number == "2"
    assert events(filled)[-1] == ("promoted", "2")


def test_the_coming_hour_is_forecast_once(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    now = history.index[HOURS - 1] + pd.Timedelta(minutes=10)
    first = score(filled, registry, guardrails, now=now)
    assert first.target == history.index[HOURS]
    assert (first.role, first.version, first.delay_hours) == ("champion", "1", 0)
    assert first.predicted_kw == pytest.approx(history[TARGET].iloc[HOURS], rel=0.5)
    again = score(filled, registry, guardrails, now=now + pd.Timedelta(minutes=20))
    assert again.reason == "already_issued"
    assert forecasts(filled) == [("champion", "1", 0, None)]


def test_two_runs_at_the_same_time_show_one_forecast(
    filled: Database,
    registry: Registry,
    dead_registry: Registry,
    guardrails: Guardrails,
    history: pd.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trained(filled, registry, guardrails)
    now = history.index[HOURS - 1]
    ask = dead_registry.champion

    def answer_after_another_run() -> ModelVersion | None:
        assert score(filled, registry, guardrails, now=now).role == "champion"
        return ask()

    monkeypatch.setattr(dead_registry, "champion", answer_after_another_run)
    assert score(filled, dead_registry, guardrails, now=now).reason == "already_issued"
    assert [role for role, *_ in forecasts(filled)] == ["champion"]


@pytest.mark.proves("ADR-0004", "M4")
@pytest.mark.parametrize(
    ("late", "role", "reason"),
    [(1, "champion", None), (2, "champion", None), (3, "fallback", "readings_late")],
)
def test_late_readings_change_the_model_and_then_the_method(
    filled: Database,
    registry: Registry,
    guardrails: Guardrails,
    history: pd.DataFrame,
    late: int,
    role: str,
    reason: str | None,
) -> None:
    trained(filled, registry, guardrails)
    now = history.index[HOURS - 1 + late]
    outcome = score(filled, registry, guardrails, now=now)
    assert (outcome.role, outcome.delay_hours, outcome.reason) == (role, late, reason)
    if role == "fallback":
        assert outcome.version == "seasonal_naive"
        assert outcome.predicted_kw == history.loc[outcome.target - WEEK, TARGET]


def test_without_a_champion_the_same_hour_last_week_is_shown(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    outcome = score(filled, registry, guardrails, now=history.index[HOURS - 1])
    assert (outcome.role, outcome.reason) == ("fallback", "no_champion")
    assert outcome.predicted_kw == history[TARGET].iloc[HOURS - 168]
    assert forecasts(filled) == [("fallback", "seasonal_naive", 0, "no_champion")]


def test_a_registry_outage_does_not_stop_the_dashboard(
    filled: Database, dead_registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    outcome = score(filled, dead_registry, guardrails, now=history.index[HOURS - 1])
    assert (outcome.role, outcome.reason) == ("fallback", "registry_unavailable")


def test_a_champion_that_cannot_be_loaded_does_not_stop_the_dashboard(
    filled: Database,
    registry: Registry,
    guardrails: Guardrails,
    history: pd.DataFrame,
    tmp_path: Path,
) -> None:
    trained(filled, registry, guardrails)
    lose_files(tmp_path)
    outcome = score(filled, registry, guardrails, now=history.index[HOURS - 1])
    assert (outcome.role, outcome.reason) == ("fallback", "champion_unusable")


def test_nothing_is_shown_when_there_is_nothing_to_go_by(
    database: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    outcome = score(database, registry, guardrails, now=history.index[0])
    assert (outcome.role, outcome.predicted_kw, outcome.reason) == (None, None, "no_history")
    assert forecasts(database) == []


def test_a_challenger_is_logged_next_to_the_champion(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    lenient = adjusted(guardrails, gates={"min_improvement": 0.0})
    trained(filled, registry, lenient, force=True)
    outcome = score(filled, registry, guardrails, now=history.index[HOURS - 1])
    assert outcome.version == "1"
    assert forecasts(filled) == [("challenger", "2", 0, None), ("champion", "1", 0, None)]


@pytest.mark.proves("T2")
def test_replaying_the_holdout_gives_exactly_the_error_the_gates_saw(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    outcome = trained(filled, registry, guardrails)
    result = replay(filled, registry, guardrails, history.index[0], history.index[HOURS])
    assert result.start == history.index[HOURS - 336]
    assert result.forecasts == 336
    assert result.mae_kw == pytest.approx(outcome.metrics["mae"], abs=1e-9)
    again = replay(filled, registry, guardrails, history.index[HOURS - 24], history.index[HOURS])
    assert again.forecasts == 24
    assert len(forecasts(filled)) == 336


def test_a_replay_of_nothing_says_why(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    champion = registry.champion()
    assert champion is not None
    end = history.index[HOURS]
    periods = {
        "the end is not after the start": (end, end - 24 * HOUR),
        f"from {champion.tags['holdout_start']} on": (history.index[0], history.index[24]),
        "no readings": (end + 100 * WEEK, end + 101 * WEEK),
    }
    for reason, (start, stop) in periods.items():
        outcome = replay(filled, registry, guardrails, start, stop)
        assert (outcome.forecasts, outcome.mae_kw) == (0, None)
        assert reason in str(outcome.reason)
    assert replay(filled, registry, guardrails, end - 24 * HOUR, end).reason is None


def test_a_model_is_only_replayed_on_the_readings_it_was_made_for(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    add(filled, history.iloc[:HOURS] / 100, source="esp32")
    esp32 = adjusted(guardrails, training={"source": "esp32"})
    with pytest.raises(LookupError, match="building_meter, not on esp32"):
        replay(filled, registry, esp32, history.index[HOURS - 48], history.index[HOURS])
    assert forecasts(filled) == []


@pytest.mark.parametrize("job", [replay, reproduce])
def test_jobs_about_a_model_of_an_older_release_ask_for_a_new_one(
    filled: Database,
    registry: Registry,
    guardrails: Guardrails,
    history: pd.DataFrame,
    job: Callable[..., Any],
) -> None:
    register_a_model_of_an_older_release(registry)
    arguments = (
        (filled, registry, guardrails, history.index[0], history.index[HOURS])
        if job is replay
        else (filled, registry)
    )
    with pytest.raises(UnusableModelError, match="train a new model"):
        job(*arguments, version="1")


@pytest.mark.proves("T2")
def test_live_scoring_and_replay_agree_hour_by_hour(
    database: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    holes = history.index[[HOURS - 9, HOURS - 6, HOURS - 5, HOURS - 4, HOURS - 3]]
    add(database, history.iloc[:HOURS].drop(holes))
    trained(database, registry, guardrails)
    targets = history.index[HOURS - 12 : HOURS]
    live = {at: score(database, registry, guardrails, now=at - HOUR) for at in targets}
    assert {outcome.role for outcome in live.values()} == {"champion", "fallback"}
    replay(database, registry, guardrails, targets[0], targets[-1] + HOUR)
    with psycopg.connect(database.url) as connection:
        rows = connection.execute(
            "SELECT target_ts, predicted_kw, model_version, delay_hours, reason FROM forecasts "
            "WHERE role = 'replay' ORDER BY target_ts"
        ).fetchall()
    assert len(rows) == len(targets)
    for at, (_, kilowatts, version, delay, reason) in zip(targets, rows, strict=True):
        outcome = live[at]
        assert (kilowatts, version, delay, reason) == (
            outcome.predicted_kw,
            outcome.version,
            outcome.delay_hours,
            outcome.reason,
        )


@pytest.mark.proves("T7")
def test_a_model_can_be_rebuilt_even_after_gaps_were_filled_later(
    database: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    late = history.index[500:520]
    add(database, history.iloc[:HOURS].drop(late))
    trained(database, registry, guardrails)
    add(database, history.loc[late])
    other_settings = adjusted(guardrails, training={"random_state": 7})
    assert other_settings != guardrails
    result = reproduce(database, registry, "1")
    assert result.reproduced
    assert result.largest_difference_kw == 0
    assert result.problem is None


@pytest.mark.proves("T7")
def test_a_model_can_be_rebuilt_when_an_import_ran_during_its_training(
    database: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    late = history.index[500:520]
    add(database, history.iloc[:HOURS].drop(late))
    with ThreadPoolExecutor(1) as another_command:
        with database.begin() as importing:
            importing.lock(f"ingest {SOURCE}")
            importing.add_readings(SOURCE, history.loc[late])
            training = another_command.submit(trained, database, registry, guardrails)
            while not (training.done() or somebody_waits(database)):
                time.sleep(0.01)
        assert training.result().status == "promoted"
    assert reproduce(database, registry, "1").problem is None


@pytest.mark.proves("T7")
def test_changed_data_is_noticed_when_rebuilding(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    with psycopg.connect(filled.url) as connection:
        connection.execute(
            'UPDATE readings SET "activePowerT" = "activePowerT" + 1 WHERE ts = %s',
            (history.index[700].tz_localize("Asia/Kuala_Lumpur"),),
        )
    result = reproduce(filled, registry, "1")
    assert not result.reproduced
    assert result.problem == "the stored readings differ from the ones the model was trained on"


@pytest.mark.proves("T7")
def test_other_training_settings_are_noticed_when_rebuilding(
    filled: Database, registry: Registry, guardrails: Guardrails, tmp_path: Path
) -> None:
    trained(filled, registry, guardrails)
    [stored] = (tmp_path / "artifacts").rglob("guardrails.yaml")
    text = stored.read_text(encoding="utf-8")
    stored.write_text(text.replace("num_leaves: 31", "num_leaves: 7"), encoding="utf-8")
    result = reproduce(filled, registry, "1")
    assert not result.reproduced
    assert result.largest_difference_kw is not None
    assert result.largest_difference_kw > 1
    assert result.problem is not None
    assert "lightgbm" in result.problem


@dataclass(frozen=True)
class Shifted:
    model: Regressor
    kilowatts: float

    def predict(self, features: pd.DataFrame) -> np.ndarray:
        return self.model.predict(features) + self.kilowatts


@pytest.mark.parametrize(("kilowatts", "reproduced"), [(5e-7, True), (2e-6, False)])
def test_only_rounding_differences_are_forgiven(
    filled: Database,
    registry: Registry,
    guardrails: Guardrails,
    monkeypatch: pytest.MonkeyPatch,
    kilowatts: float,
    reproduced: bool,
) -> None:
    trained(filled, registry, guardrails)
    original = registry.load(registry.version("1"))
    shifted = {delay: Shifted(model, kilowatts) for delay, model in original.models.items()}
    monkeypatch.setattr(registry, "load", lambda version: Bundle(shifted))
    result = reproduce(filled, registry, "1")
    assert result.largest_difference_kw == pytest.approx(kilowatts, rel=1e-3)
    assert result.reproduced == reproduced


def test_status_shows_what_an_operator_needs(
    filled: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    trained(filled, registry, guardrails)
    now = history.index[HOURS + 1] + pd.Timedelta(minutes=20)
    score(filled, registry, guardrails, now=now)
    report = status(filled, registry, guardrails, now=now)
    assert json.loads(json.dumps(report)) == report
    [source] = report["sources"]
    assert (source["source"], source["hours"], source["age_hours"]) == (SOURCE, HOURS, 2.3)
    assert report["champion"] == {"version": "1", "problem": None}
    assert report["challenger"] is None
    assert report["latest_forecast"]["role"] == "champion"
    assert [event["event"] for event in report["model_events"]] == ["promoted", "trained"]


def test_status_works_while_the_registry_is_down(
    filled: Database, dead_registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    report = status(filled, dead_registry, guardrails, now=history.index[HOURS])
    assert report["champion"] == {"version": None, "problem": "registry_unavailable"}


def test_a_chiller_that_was_off_last_week_is_still_forecast_plausibly(
    database: Database, registry: Registry, guardrails: Guardrails, history: pd.DataFrame
) -> None:
    off = history.index[HOURS - 200 : HOURS - 150]
    add(database, with_power(history, off, 0.0).iloc[:HOURS])
    outcome = trained(database, registry, guardrails)
    assert outcome.metrics["lowest"] >= 0
    assert np.isfinite(outcome.metrics["mae"])


@pytest.mark.parametrize("job", [replay, reproduce])
def test_jobs_about_a_model_explain_that_there_is_none(
    filled: Database,
    registry: Registry,
    guardrails: Guardrails,
    history: pd.DataFrame,
    job: Callable[..., Any],
) -> None:
    arguments = (
        (filled, registry, guardrails, history.index[0], history.index[1])
        if job is replay
        else (filled, registry, None)
    )
    with pytest.raises(LookupError, match="no champion"):
        job(*arguments)
