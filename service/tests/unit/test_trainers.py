import json
import re
import shutil
import tomllib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from chiller_forecast.adapters.bundles import UnusableModelError, load_bundle, save_bundle
from chiller_forecast.adapters.trainers import ModelKind, model_kind
from chiller_forecast.adapters.trainers.automl import AutoMl
from chiller_forecast.config import Guardrails, TrainingConfig
from chiller_forecast.domain.features import build_features, feature_names, observed
from chiller_forecast.domain.training import Bundle, Window, fit_bundle
from service.tests.support import make_readings

ROOT = Path(__file__).resolve().parents[3]
HOUR = pd.Timedelta(hours=1)
CONFIG: TrainingConfig = Guardrails.load().training


@pytest.fixture(scope="module")
def history() -> pd.DataFrame:
    return make_readings(24 * 60)


def fitted(history: pd.DataFrame, config: TrainingConfig = CONFIG) -> Bundle:
    end = history.index[-1] + HOUR
    split = Window(history.index[0], end - 336 * HOUR, end)
    trainer = model_kind(config.trainer).trainer(config)
    return fit_bundle(history, split, trainer, delays=[0, 1], config=config)


def predictions(bundle: Bundle, history: pd.DataFrame) -> dict[int, np.ndarray]:
    return {
        delay: bundle.predict(observed(build_features(history, delay)), delay)
        for delay in bundle.delays
    }


@pytest.mark.proves("ADR-0003")
def test_the_packaged_configuration_trains_with_lightgbm() -> None:
    assert CONFIG.trainer == "lightgbm"
    assert isinstance(model_kind("lightgbm"), ModelKind)


@pytest.mark.proves("T7", "ADR-0005")
@pytest.mark.parametrize("threads", [1, 2])
def test_training_twice_gives_identical_models(history: pd.DataFrame, threads: int) -> None:
    engine = CONFIG.lightgbm.model_copy(update={"num_threads": threads})
    other = CONFIG.model_copy(update={"lightgbm": engine})
    first, second = fitted(history), fitted(history, other)
    for delay, values in predictions(first, history).items():
        np.testing.assert_array_equal(values, predictions(second, history)[delay])


@pytest.mark.proves("T6")
def test_the_training_budget_is_a_fixed_plan(history: pd.DataFrame, tmp_path: Path) -> None:
    save_bundle(fitted(history), "lightgbm", tmp_path / "bundle")
    text = (tmp_path / "bundle" / "delay-0" / "model.txt").read_text(encoding="utf-8")
    assert text.count("Tree=") == CONFIG.lightgbm.num_iterations


@pytest.mark.proves("T7")
def test_the_settings_that_make_training_repeatable_are_stored_in_the_model(
    history: pd.DataFrame, tmp_path: Path
) -> None:
    save_bundle(fitted(history), "lightgbm", tmp_path / "bundle")
    text = (tmp_path / "bundle" / "delay-0" / "model.txt").read_text(encoding="utf-8")
    stored = dict(re.findall(r"^\[(\w+): (.*)\]$", text, flags=re.MULTILINE))
    assert (stored["deterministic"], stored["force_row_wise"]) == ("1", "1")
    assert (stored["seed"], stored["num_threads"]) == ("42", "1")


def test_training_and_predicting_print_nothing(
    history: pd.DataFrame, capfd: pytest.CaptureFixture[str]
) -> None:
    predictions(fitted(history), history)
    assert capfd.readouterr() == ("", "")


def test_a_model_learns_more_than_the_average(history: pd.DataFrame) -> None:
    rows = observed(build_features(history)).iloc[-336:]
    error = np.abs(rows["activePowerT"] - fitted(history).predict(rows, 0)).mean()
    assert error < 0.2 * np.abs(rows["activePowerT"] - rows["activePowerT"].mean()).mean()


@pytest.mark.proves("T2")
def test_a_saved_model_predicts_the_same_after_loading(
    history: pd.DataFrame, tmp_path: Path
) -> None:
    bundle = fitted(history)
    save_bundle(bundle, "lightgbm", tmp_path / "bundle")
    loaded = load_bundle(tmp_path / "bundle")
    assert loaded.delays == bundle.delays
    for delay, values in predictions(bundle, history).items():
        np.testing.assert_array_equal(values, predictions(loaded, history)[delay])


@pytest.mark.proves("T2")
def test_a_model_made_for_other_features_is_refused(history: pd.DataFrame, tmp_path: Path) -> None:
    path = tmp_path / "bundle"
    save_bundle(fitted(history), "lightgbm", path)
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["features"]["1"] == feature_names(1)
    manifest["features"]["1"] = manifest["features"]["1"][::-1]
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(UnusableModelError, match="features"):
        load_bundle(path)


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (lambda path: (path / "manifest.json").unlink(), "manifest"),
        (lambda path: (path / "manifest.json").write_text("{", encoding="utf-8"), "manifest"),
        (lambda path: (path / "manifest.json").write_text('{"format": "9"}'), "format 9"),
        (lambda path: (path / "delay-1" / "model.txt").unlink(), "delay-1"),
        (lambda path: (path / "delay-1" / "model.txt").write_text("tree\n"), "delay-1"),
    ],
)
def test_a_damaged_model_is_refused_with_a_reason(
    history: pd.DataFrame, tmp_path: Path, damage: object, reason: str
) -> None:
    path = tmp_path / "bundle"
    save_bundle(fitted(history), "lightgbm", path)
    assert callable(damage)
    damage(path)
    with pytest.raises(UnusableModelError, match=reason):
        load_bundle(path)


def test_a_model_is_only_saved_as_what_it_is(tmp_path: Path) -> None:
    class Constant:
        def predict(self, features: pd.DataFrame) -> np.ndarray:
            return np.zeros(len(features))

    with pytest.raises(TypeError, match="Constant"):
        save_bundle(Bundle({0: Constant()}), "lightgbm", tmp_path / "bundle")


def test_an_unknown_trainer_is_refused() -> None:
    with pytest.raises(UnusableModelError, match="magic"):
        model_kind("magic")


@pytest.mark.proves("ADR-0003")
def test_mljar_without_its_optional_package_explains_how_to_get_it(
    monkeypatch: pytest.MonkeyPatch, history: pd.DataFrame, tmp_path: Path
) -> None:
    monkeypatch.setitem(__import__("sys").modules, "supervised", None)
    config = CONFIG.model_copy(update={"trainer": "mljar"})
    with pytest.raises(UnusableModelError, match="mljar extra"):
        model_kind("mljar").trainer(config)
    save_bundle(fitted(history), "lightgbm", tmp_path / "bundle")
    manifest = tmp_path / "bundle" / "manifest.json"
    text = manifest.read_text(encoding="utf-8").replace('"lightgbm"', '"mljar"')
    manifest.write_text(text, encoding="utf-8")
    with pytest.raises(UnusableModelError, match=r"^MLJAR models need the mljar extra"):
        load_bundle(tmp_path / "bundle")


class ReadsItsFilesAtTheFirstForecast:
    def __init__(self, results_path: str) -> None:
        self.results_path = results_path
        self.kilowatts: float | None = None

    def load(self, path: str) -> None:
        self.kilowatts = float((Path(path) / "params.json").read_text(encoding="utf-8"))

    def predict(self, features: pd.DataFrame) -> list[float | None]:
        if self.kilowatts is None:
            self.load(self.results_path)
        return [self.kilowatts] * len(features)


@pytest.mark.proves("ADR-0003")
def test_a_loaded_mljar_model_forecasts_without_its_files(
    monkeypatch: pytest.MonkeyPatch, history: pd.DataFrame, tmp_path: Path
) -> None:
    library = SimpleNamespace(AutoML=ReadsItsFilesAtTheFirstForecast)
    monkeypatch.setitem(__import__("sys").modules, "supervised", library)
    (tmp_path / "trained").mkdir()
    (tmp_path / "trained" / "params.json").write_text("42.5", encoding="utf-8")
    trained = AutoMl(tmp_path / "trained", ReadsItsFilesAtTheFirstForecast("trained"))
    save_bundle(Bundle({0: trained}), "mljar", tmp_path / "bundle")
    loaded = load_bundle(tmp_path / "bundle")
    shutil.rmtree(tmp_path / "bundle")
    assert set(predictions(loaded, history)[0]) == {42.5}


def test_the_command_in_that_explanation_works_from_the_repository_root() -> None:
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert settings["project"]["optional-dependencies"]["mljar"] == ["chiller-forecast[mljar]"]


@pytest.mark.slow
@pytest.mark.filterwarnings("ignore:This module was deprecated in version 0.3.0:DeprecationWarning")
@pytest.mark.proves("T1", "T7", "ADR-0003", "ADR-0005")
def test_mljar_is_repeatable_and_survives_saving(history: pd.DataFrame, tmp_path: Path) -> None:
    plan = CONFIG.mljar.model_copy(
        update={"algorithms": ["LightGBM"], "folds": 2, "fold_hours": 168}
    )
    config = CONFIG.model_copy(update={"trainer": "mljar", "mljar": plan})
    first, second = fitted(history, config), fitted(history, config)
    save_bundle(first, "mljar", tmp_path / "bundle")
    loaded = load_bundle(tmp_path / "bundle")
    shutil.rmtree(tmp_path / "bundle")
    for delay, values in predictions(first, history).items():
        np.testing.assert_array_equal(values, predictions(second, history)[delay])
        np.testing.assert_array_equal(values, predictions(loaded, history)[delay])
