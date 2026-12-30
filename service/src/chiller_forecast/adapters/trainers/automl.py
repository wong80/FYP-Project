import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.model_selection import TimeSeriesSplit

from chiller_forecast.adapters.trainers.kinds import ModelKind, UnusableModelError
from chiller_forecast.config import TrainingConfig
from chiller_forecast.domain.training import Regressor

SECONDS_PER_MODEL = 600
ONE_MODEL_PER_ALGORITHM = {
    "model_time_limit": SECONDS_PER_MODEL,
    "start_random_models": 1,
    "hill_climbing_steps": 0,
    "top_models_to_improve": 0,
    "boost_on_errors": False,
}
TIME_ORDERED = {
    "validation_strategy": {"validation_type": "custom"},
    "stack_models": False,
}
QUIET = {
    "explain_level": 0,
    "golden_features": False,
    "features_selection": False,
    "verbose": 0,
}


@dataclass(frozen=True)
class AutoMl:
    directory: Path
    engine: Any

    def predict(self, features: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.engine.predict(features.astype(float)), dtype=float)


class AutoMlTrainer:
    def __init__(self, config: TrainingConfig) -> None:
        self.config = config
        self.engine = _automl_class()

    def fit(self, features: pd.DataFrame, target: pd.Series) -> AutoMl:
        plan = self.config.mljar
        directory = Path(tempfile.mkdtemp(prefix="chiller-mljar-"))
        engine = self.engine(
            results_path=str(directory),
            mode="Compete",
            ml_task="regression",
            eval_metric="rmse",
            algorithms=plan.algorithms,
            random_state=self.config.random_state,
            train_ensemble=True,
            **ONE_MODEL_PER_ALGORITHM,
            **TIME_ORDERED,
            **QUIET,
        )
        folds = TimeSeriesSplit(n_splits=plan.folds, test_size=plan.fold_hours)
        engine.fit(features.astype(float), target, cv=list(folds.split(features)))
        return AutoMl(directory, engine)


def save(model: Regressor, directory: Path) -> None:
    if not isinstance(model, AutoMl):
        raise TypeError(f"cannot save {type(model).__name__} as an MLJAR model")
    shutil.copytree(model.directory, directory, dirs_exist_ok=True)


def load(directory: Path) -> AutoMl:
    engine = _automl_class()(results_path=str(directory))
    engine.load(str(directory))
    return AutoMl(directory, engine)


def _automl_class() -> Any:
    try:
        from supervised import AutoML
    except ImportError as error:
        raise UnusableModelError(
            "MLJAR models need the mljar extra: uv sync --extra mljar"
        ) from error
    return AutoML


KIND = ModelKind("mljar-supervised", AutoMlTrainer, save, load)
