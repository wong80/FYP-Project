import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from chiller_forecast.adapters.bundles import UnusableModelError
from chiller_forecast.adapters.registry import (
    Registry,
    RegistryUnavailableError,
    TrainingRecord,
    UnknownVersionError,
)
from chiller_forecast.adapters.trainers import model_kind
from chiller_forecast.config import Guardrails, TrainingConfig
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.features import build_features
from chiller_forecast.domain.training import Bundle, Window, fit_bundle
from service.tests.support import make_readings

CONFIG: TrainingConfig = Guardrails.load().training
RECORD = TrainingRecord(
    trainer="lightgbm",
    parameters={"source": "building_meter", "random_state": 42},
    metrics={"holdout_mae": 14.4, "holdout_mae_weekend": float("nan")},
    tags={"data_end": "2024-12-07 00:00:00"},
    documents={"gates.json": {"gates": []}, "guardrails.yaml": "training: {}\n"},
)


@pytest.fixture(scope="module")
def history() -> pd.DataFrame:
    return make_readings(24 * 40)


@pytest.fixture(scope="module")
def bundle(history: pd.DataFrame) -> Bundle:
    end = history.index[-1] + HOUR
    split = Window(history.index[0], end - 48 * HOUR, end)
    return fit_bundle(
        history, split, model_kind("lightgbm").trainer(CONFIG), delays=[0], config=CONFIG
    )


def test_an_empty_registry_has_no_models(registry: Registry) -> None:
    assert registry.champion() is None
    assert registry.challenger() is None
    assert registry.newest() is None


def test_a_registered_model_comes_back_unchanged(
    registry: Registry, bundle: Bundle, history: pd.DataFrame
) -> None:
    version = registry.register(bundle, RECORD)
    assert version.number == "1"
    assert version.tags["data_end"] == "2024-12-07 00:00:00"
    assert version.compatible
    rows = build_features(history)
    loaded = registry.load(registry.version("1"))
    np.testing.assert_array_equal(loaded.predict(rows, 0), bundle.predict(rows, 0))


def test_the_training_run_keeps_everything_needed_to_repeat_it(
    registry: Registry, bundle: Bundle
) -> None:
    version = registry.register(bundle, RECORD)
    run = registry.client.get_run(version.run_id)
    assert run.data.params == {"source": "building_meter", "random_state": "42"}
    assert run.data.metrics == {"holdout_mae": 14.4}
    assert run.info.status == "FINISHED"
    assert registry.document(version, "guardrails.yaml") == "training: {}\n"


def test_aliases_follow_approval_and_rollback(registry: Registry, bundle: Bundle) -> None:
    for _ in range(3):
        registry.register(bundle, RECORD)
    assert registry.promote("1") is None
    registry.propose("3")
    champion, challenger, newest = registry.champion(), registry.challenger(), registry.newest()
    assert champion is not None
    assert challenger is not None
    assert newest is not None
    assert [champion.number, challenger.number, newest.number] == ["1", "3", "3"]
    assert registry.promote("3") == "1"
    assert registry.challenger() is None
    assert registry.promote("1") == "3"


@pytest.mark.parametrize("number", ["7", "latest"])
def test_an_unknown_version_is_an_error(registry: Registry, bundle: Bundle, number: str) -> None:
    registry.register(bundle, RECORD)
    with pytest.raises(UnknownVersionError, match=number):
        registry.promote(number)
    assert registry.champion() is None


def test_only_a_known_version_can_be_proposed(registry: Registry, bundle: Bundle) -> None:
    registry.register(bundle, RECORD)
    with pytest.raises(UnknownVersionError, match="no version 7"):
        registry.propose("7")
    assert registry.challenger() is None


def test_every_training_run_lands_in_the_same_experiment(
    registry: Registry, bundle: Bundle
) -> None:
    versions = [registry.register(bundle, RECORD) for _ in range(2)]
    runs = [registry.client.get_run(version.run_id) for version in versions]
    [experiment] = {run.info.experiment_id for run in runs}
    assert registry.client.get_experiment(experiment).name == "chiller-forecast"


def test_a_missing_document_is_named(registry: Registry, bundle: Bundle) -> None:
    version = registry.register(bundle, RECORD)
    with pytest.raises(UnusableModelError, match=r"version 1 has no stored notes\.txt"):
        registry.document(version, "notes.txt")


def test_a_model_of_an_older_release_is_recognised(registry: Registry, bundle: Bundle) -> None:
    usable = registry.register(bundle, RECORD)
    client = registry.client
    client.create_model_version(registry.model_name, source="runs:/0/model")
    client.set_registered_model_alias(registry.model_name, "champion", "2")
    champion, newest = registry.champion(), registry.newest()
    assert champion is not None
    assert not champion.compatible
    with pytest.raises(UnusableModelError, match="older release"):
        registry.load(champion)
    assert newest == usable


def test_missing_files_are_an_unusable_model(
    registry: Registry, bundle: Bundle, tmp_path: Path
) -> None:
    version = registry.register(bundle, RECORD)
    for path in (tmp_path / "artifacts").rglob("manifest.json"):
        path.unlink()
    with pytest.raises(UnusableModelError, match="manifest"):
        registry.load(version)


@pytest.mark.proves("ADR-0004")
def test_an_unreachable_registry_is_reported_quickly_and_not_mistaken_for_an_empty_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = Registry("http://127.0.0.1:9", "chiller-power")
    started = time.monotonic()
    with pytest.raises(RegistryUnavailableError):
        registry.champion()
    assert time.monotonic() - started < 15
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    for question in (registry.challenger, registry.newest, lambda: registry.version("1")):
        with pytest.raises(RegistryUnavailableError):
            question()


def test_the_registry_library_does_not_phone_home(registry: Registry) -> None:
    import mlflow.telemetry

    assert registry.champion() is None
    assert mlflow.telemetry.get_telemetry_client() is None
