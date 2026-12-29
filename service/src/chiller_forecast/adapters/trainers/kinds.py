from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

from chiller_forecast.config import TrainingConfig
from chiller_forecast.domain.training import Regressor, Trainer

MODULES = {
    "lightgbm": "chiller_forecast.adapters.trainers.gradient_boosting",
    "mljar": "chiller_forecast.adapters.trainers.automl",
}


class UnusableModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelKind:
    package: str
    trainer: Callable[[TrainingConfig], Trainer]
    save: Callable[[Regressor, Path], None]
    load: Callable[[Path], Regressor]


def model_kind(name: str) -> ModelKind:
    if name not in MODULES:
        raise UnusableModelError(f"unknown trainer {name!r}, expected one of {sorted(MODULES)}")
    kind: ModelKind = import_module(MODULES[name]).KIND
    return kind
