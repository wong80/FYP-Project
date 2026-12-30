from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from chiller_forecast.config import Guardrails, MissingSettingError, Settings


def override(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "override.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_packaged_values_load_without_any_file_or_variable() -> None:
    guardrails = Guardrails.load()
    assert guardrails.training.source == "building_meter"
    assert guardrails.validation.phase_voltage_v == (200, 270)
    assert guardrails.publication_delay_hours("esp32") == 1


def test_an_override_changes_only_what_it_names(tmp_path: Path) -> None:
    path = override(
        tmp_path, "gates: {min_r2: 0.9}\nsources: {esp32: {publication_delay_hours: 2}}\n"
    )
    changed, packaged = Guardrails.load(path), Guardrails.load()
    assert changed.gates.min_r2 == 0.9
    assert changed.gates.max_vs_naive == packaged.gates.max_vs_naive
    assert changed.publication_delay_hours("esp32") == 2
    assert changed.publication_delay_hours("building_meter") == 0
    assert changed.training == packaged.training


def test_an_empty_override_changes_nothing(tmp_path: Path) -> None:
    assert Guardrails.load(override(tmp_path, "")) == Guardrails.load()


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("training: {time_limit_s: 600}", "time_limit_s"),
        ("trainin: {}", "trainin"),
        ("gates: {min_r2: high}", "min_r2"),
        ("gates: {min_r2: 1.5}", "min_r2"),
        ("validation: {phase_voltage_v: [270, 200]}", "phase_voltage_v"),
        ("validation: {phase_voltage_v: [200, 200]}", "phase_voltage_v"),
        ("validation: {phase_voltage_v: [200]}", "phase_voltage_v"),
        ("validation: {min_completeness: 1.5}", "min_completeness"),
        ("training: {holdout_hours: 0}", "holdout_hours"),
        ("training: {source: moon}", "moon"),
        ("training: {trainer: magic}", "trainer"),
        ("scoring: {max_delay_hours: 30}", "max_delay_hours"),
        ("sources: {building_meter: {publication_delay_hours: 3}}", "never be used"),
        ("training: {lightgbm: {num_leaves: 1}}", "num_leaves"),
        ("training: {max_history_days: 97}", "at least 2352 hours"),
        ("- a list", "valid dictionary"),
    ],
)
def test_mistakes_are_named(tmp_path: Path, text: str, names: str) -> None:
    with pytest.raises(ValidationError, match=names):
        Guardrails.load(override(tmp_path, text))


@pytest.mark.parametrize(
    "text",
    [
        "training: {max_history_days: 98}",
        "sources: {building_meter: {publication_delay_hours: 2}}",
    ],
)
def test_the_tightest_values_that_still_work_are_accepted(tmp_path: Path, text: str) -> None:
    assert Guardrails.load(override(tmp_path, text)) != Guardrails.load()


def test_values_cannot_change_while_a_job_runs() -> None:
    with pytest.raises(ValidationError, match="frozen"):
        Guardrails.load().training.source = "esp32"


def test_unknown_source_is_an_error_that_lists_the_known_ones() -> None:
    with pytest.raises(KeyError, match="building_meter, esp32"):
        Guardrails.load().publication_delay_hours("moon")


def test_values_survive_being_written_down_and_read_back() -> None:
    guardrails = Guardrails.load()
    assert Guardrails.model_validate(yaml.safe_load(guardrails.to_yaml())) == guardrails


def test_settings_come_from_the_environment() -> None:
    settings = Settings.from_environment(
        {"DATABASE_URL": "postgresql://u:p@h/d", "FIREBASE_DB_URL": "", "GIT_SHA": "abc"}
    )
    assert settings.database_url == "postgresql://u:p@h/d"
    assert settings.model_name == "chiller-power"
    assert settings.mlflow_tracking_uri == "http://localhost:5000"
    assert settings.firebase is None
    assert settings.git_sha == "abc"


def test_firebase_needs_all_three_settings() -> None:
    environment = {"DATABASE_URL": "x", "FIREBASE_DB_URL": "https://example.firebaseio.com"}
    with pytest.raises(MissingSettingError, match="FIREBASE_UID, GOOGLE_APPLICATION_CREDENTIALS"):
        Settings.from_environment(environment)
    complete = environment | {"FIREBASE_UID": "u", "GOOGLE_APPLICATION_CREDENTIALS": "key.json"}
    firebase = Settings.from_environment(complete).firebase
    assert firebase is not None
    assert firebase.credentials_file == Path("key.json")


def test_a_missing_database_url_is_explained() -> None:
    with pytest.raises(MissingSettingError, match="DATABASE_URL"):
        Settings.from_environment({})


def test_passwords_never_show_up_when_settings_are_printed() -> None:
    settings = Settings.from_environment({"DATABASE_URL": "postgresql://u:hunter2@h/d"})
    assert "hunter2" not in repr(settings)
