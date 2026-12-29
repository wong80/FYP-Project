from dataclasses import dataclass
from pathlib import Path

import lightgbm
import numpy as np
import pandas as pd

from chiller_forecast.adapters.trainers.kinds import ModelKind
from chiller_forecast.config import TrainingConfig
from chiller_forecast.domain.training import Regressor

MODEL_FILE = "model.txt"
REPEATABLE = {
    "objective": "regression",
    "deterministic": True,
    "force_row_wise": True,
    "verbosity": -1,
}


@dataclass(frozen=True)
class GradientBoosting:
    booster: lightgbm.Booster

    def predict(self, features: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.booster.predict(features.to_numpy(dtype=float)), dtype=float)


@dataclass(frozen=True)
class GradientBoostingTrainer:
    config: TrainingConfig

    def fit(self, features: pd.DataFrame, target: pd.Series) -> GradientBoosting:
        plan = self.config.lightgbm.model_dump()
        rounds = plan.pop("num_iterations")
        dataset = lightgbm.Dataset(
            features.to_numpy(dtype=float),
            target.to_numpy(dtype=float),
            feature_name=list(features.columns),
        )
        parameters = REPEATABLE | plan | {"seed": self.config.random_state}
        return GradientBoosting(lightgbm.train(parameters, dataset, num_boost_round=rounds))


def save(model: Regressor, directory: Path) -> None:
    if not isinstance(model, GradientBoosting):
        raise TypeError(f"cannot save {type(model).__name__} as a LightGBM model")
    text = model.booster.model_to_string()
    (directory / MODEL_FILE).write_text(text, encoding="utf-8", newline="\n")


def load(directory: Path) -> GradientBoosting:
    text = (directory / MODEL_FILE).read_text(encoding="utf-8")
    return GradientBoosting(lightgbm.Booster(model_str=text))


KIND = ModelKind("lightgbm", GradientBoostingTrainer, save, load)
