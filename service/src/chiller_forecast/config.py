import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    model_validator,
)


def _ordered(bounds: tuple[float, float]) -> tuple[float, float]:
    if bounds[0] >= bounds[1]:
        raise ValueError(f"lower bound {bounds[0]} must be below upper bound {bounds[1]}")
    return bounds


Bounds = Annotated[tuple[float, float], AfterValidator(_ordered)]
Share = Annotated[float, Field(ge=0, le=1)]


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceConfig(Section):
    publication_delay_hours: Annotated[int, Field(ge=0, le=12)]


class ValidationConfig(Section):
    earliest_timestamp: date
    future_tolerance_minutes: NonNegativeFloat
    phase_voltage_v: Bounds
    line_voltage_v: Bounds
    current_a: Bounds
    active_power_total_kw: Bounds
    phase_sum_tolerance_kw: PositiveFloat
    apparent_power_slack: Annotated[float, Field(ge=1)]
    energy_rate_rel_tolerance: NonNegativeFloat
    energy_rate_abs_tolerance_kwh: NonNegativeFloat
    stuck_run_hours: Annotated[int, Field(ge=2)]
    spike_robust_z: PositiveFloat
    spike_min_samples: Annotated[int, Field(ge=2)]
    min_completeness: Share


class LightgbmConfig(Section):
    num_iterations: PositiveInt
    learning_rate: PositiveFloat
    num_leaves: Annotated[int, Field(ge=2)]
    min_data_in_leaf: PositiveInt
    num_threads: PositiveInt


class MljarConfig(Section):
    algorithms: Annotated[list[str], Field(min_length=1)]
    folds: Annotated[int, Field(ge=2)]
    fold_hours: Annotated[int, Field(ge=24)]


class TrainingConfig(Section):
    source: str
    trainer: Literal["lightgbm", "mljar"]
    lightgbm: LightgbmConfig
    mljar: MljarConfig
    random_state: NonNegativeInt
    holdout_hours: Annotated[int, Field(ge=24)]
    min_training_hours: Annotated[int, Field(ge=336)]
    max_history_days: PositiveInt
    min_new_hours: NonNegativeInt
    hidden_lag_share: Annotated[float, Field(ge=0, lt=1)]
    auto_promote_first_model: bool
    auto_promote: bool

    @model_validator(mode="after")
    def _window_holds_training_and_holdout(self) -> Self:
        needed = self.min_training_hours + self.holdout_hours
        if self.max_history_days * 24 < needed:
            raise ValueError(f"max_history_days must cover at least {needed} hours")
        return self


class GateConfig(Section):
    min_improvement: Share
    max_vs_naive: PositiveFloat
    min_r2: Annotated[float, Field(le=1)]
    max_segment_regression: PositiveFloat
    max_abs_bias_kw: PositiveFloat
    max_pred_vs_hist_max: PositiveFloat


class ScoringConfig(Section):
    max_delay_hours: Annotated[int, Field(ge=0, le=12)]


class FirebaseConfig(Section):
    refetch_hours: Annotated[int, Field(ge=1)]
    min_samples_per_hour: Annotated[int, Field(ge=1, le=3600)]
    power_unit_divisor: PositiveFloat


class Guardrails(Section):
    sources: dict[str, SourceConfig]
    validation: ValidationConfig
    training: TrainingConfig
    gates: GateConfig
    scoring: ScoringConfig
    firebase: FirebaseConfig

    @model_validator(mode="after")
    def _training_source_can_be_forecast(self) -> Self:
        source = self.sources.get(self.training.source)
        if source is None:
            raise ValueError(f"training source {self.training.source!r} is not in sources")
        if source.publication_delay_hours > self.scoring.max_delay_hours:
            raise ValueError(
                f"{self.training.source} publishes {source.publication_delay_hours} h late, more "
                f"than scoring.max_delay_hours, so a model would never be used"
            )
        return self

    @classmethod
    def load(cls, override: Path | None = None) -> Self:
        packaged = resources.files("chiller_forecast").joinpath("guardrails.yaml")
        values = yaml.safe_load(packaged.read_text(encoding="utf-8"))
        if override is not None:
            changes = yaml.safe_load(override.read_text(encoding="utf-8"))
            values = _merged(values, changes) if changes is not None else values
        return cls.model_validate(values)

    def publication_delay_hours(self, source: str) -> int:
        if source not in self.sources:
            raise KeyError(f"unknown source {source!r}, expected one of: {', '.join(self.sources)}")
        return self.sources[source].publication_delay_hours

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.model_dump(mode="json"), sort_keys=False)


def _merged(base: Any, changes: Any) -> Any:
    if not (isinstance(base, dict) and isinstance(changes, dict)):
        return changes
    return base | {key: _merged(base.get(key), value) for key, value in changes.items()}


class MissingSettingError(RuntimeError):
    pass


@dataclass(frozen=True)
class FirebaseSettings:
    database_url: str
    user_id: str
    credentials_file: Path


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    mlflow_tracking_uri: str
    model_name: str
    git_sha: str
    guardrails_file: Path | None
    firebase: FirebaseSettings | None

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] = os.environ) -> Self:
        database_url = environment.get("DATABASE_URL")
        if not database_url:
            raise MissingSettingError("set DATABASE_URL to the Postgres connection string")
        guardrails_file = environment.get("GUARDRAILS_PATH")
        return cls(
            database_url=database_url,
            mlflow_tracking_uri=environment.get("MLFLOW_TRACKING_URI") or "http://localhost:5000",
            model_name=environment.get("MODEL_NAME") or "chiller-power",
            git_sha=environment.get("GIT_SHA") or "unknown",
            guardrails_file=Path(guardrails_file) if guardrails_file else None,
            firebase=_firebase_settings(environment),
        )


def _firebase_settings(environment: Mapping[str, str]) -> FirebaseSettings | None:
    if not environment.get("FIREBASE_DB_URL"):
        return None
    names = ("FIREBASE_DB_URL", "FIREBASE_UID", "GOOGLE_APPLICATION_CREDENTIALS")
    missing = [name for name in names if not environment.get(name)]
    if missing:
        raise MissingSettingError(f"the Firebase feed also needs {', '.join(missing)}")
    url, user_id, credentials = (environment[name] for name in names)
    return FirebaseSettings(url, user_id, Path(credentials))
