import json
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from chiller_forecast.adapters.bundles import (
    BUNDLE_FORMAT,
    UnusableModelError,
    load_bundle,
    save_bundle,
)
from chiller_forecast.domain.training import Bundle

EXPERIMENT = "chiller-forecast"
CHAMPION, CHALLENGER = "champion", "challenger"
FORMAT_TAG = "bundle_format"
BUNDLE_PATH = "bundle"
MLFLOW_DEFAULTS = {
    "MLFLOW_DISABLE_TELEMETRY": "true",
    "MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR": "false",
    "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "2",
    "MLFLOW_HTTP_REQUEST_TIMEOUT": "30",
}
NOT_FOUND = "RESOURCE_DOES_NOT_EXIST"
UNKNOWN = {NOT_FOUND, "INVALID_PARAMETER_VALUE"}


class RegistryUnavailableError(RuntimeError):
    pass


class UnknownVersionError(LookupError):
    pass


@dataclass(frozen=True)
class ModelVersion:
    number: str
    run_id: str
    tags: Mapping[str, str]

    @property
    def compatible(self) -> bool:
        return self.tags.get(FORMAT_TAG) == BUNDLE_FORMAT


@dataclass(frozen=True)
class TrainingRecord:
    trainer: str
    parameters: Mapping[str, Any]
    metrics: Mapping[str, float]
    tags: Mapping[str, str]
    documents: Mapping[str, Any] = field(default_factory=dict)


class Registry:
    def __init__(
        self, tracking_uri: str, model_name: str, *, artifact_location: str | None = None
    ) -> None:
        for name, value in MLFLOW_DEFAULTS.items():
            os.environ.setdefault(name, value)
        from mlflow import MlflowClient

        self.client = MlflowClient(tracking_uri=tracking_uri, registry_uri=tracking_uri)
        self.model_name = model_name
        self.artifact_location = artifact_location

    def champion(self) -> ModelVersion | None:
        return self._aliased(CHAMPION)

    def challenger(self) -> ModelVersion | None:
        return self._aliased(CHALLENGER)

    def newest(self) -> ModelVersion | None:
        found = self._ask(
            lambda: self.client.search_model_versions(
                f"name = '{self.model_name}' AND tag.{FORMAT_TAG} = '{BUNDLE_FORMAT}'",
                order_by=["version_number DESC"],
                max_results=1,
            )
        )
        return _version(found[0]) if found else None

    def version(self, number: str) -> ModelVersion:
        return _version(self._known(number))

    def load(self, version: ModelVersion) -> Bundle:
        if not version.compatible:
            raise UnusableModelError(
                f"version {version.number} was made by an older release; train a new model"
            )
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            return load_bundle(self._download(version, BUNDLE_PATH, folder))

    def document(self, version: ModelVersion, name: str) -> str:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            return self._download(version, name, folder).read_text(encoding="utf-8")

    def register(self, bundle: Bundle, record: TrainingRecord) -> ModelVersion:
        return self._ask(lambda: self._register(bundle, record))

    def propose(self, number: str) -> None:
        self._known(number)
        self._ask(
            lambda: self.client.set_registered_model_alias(self.model_name, CHALLENGER, number)
        )

    def promote(self, number: str) -> str | None:
        self._known(number)
        previous, challenger = self.champion(), self.challenger()
        self._ask(lambda: self.client.set_registered_model_alias(self.model_name, CHAMPION, number))
        if challenger is not None and challenger.number == number:
            self._ask(
                lambda: self.client.delete_registered_model_alias(self.model_name, CHALLENGER)
            )
        return None if previous is None else previous.number

    def _register(self, bundle: Bundle, record: TrainingRecord) -> ModelVersion:
        run_id = self.client.create_run(self._experiment()).info.run_id
        for name, value in record.parameters.items():
            self.client.log_param(run_id, name, value)
        for name, metric in record.metrics.items():
            if np.isfinite(metric):
                self.client.log_metric(run_id, name, metric)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            save_bundle(bundle, record.trainer, Path(folder) / BUNDLE_PATH)
            for name, document in record.documents.items():
                _write(Path(folder) / name, document)
            self.client.log_artifacts(run_id, folder)
        self.client.set_terminated(run_id)
        self._create_model()
        version = self.client.create_model_version(
            self.model_name,
            source=f"runs:/{run_id}/{BUNDLE_PATH}",
            run_id=run_id,
            tags={**record.tags, FORMAT_TAG: BUNDLE_FORMAT},
        )
        return _version(version)

    def _experiment(self) -> str:
        found = self.client.get_experiment_by_name(EXPERIMENT)
        if found is not None:
            existing: str = found.experiment_id
            return existing
        return self.client.create_experiment(EXPERIMENT, self.artifact_location)

    def _create_model(self) -> None:
        if self._model() is None:
            self.client.create_registered_model(self.model_name)

    def _model(self) -> Any:
        return self._ask(
            lambda: self.client.get_registered_model(self.model_name), missing={NOT_FOUND}
        )

    def _aliased(self, alias: str) -> ModelVersion | None:
        model = self._model()
        if model is None or alias not in model.aliases:
            return None
        return self.version(str(model.aliases[alias]))

    def _known(self, number: str) -> Any:
        found = self._ask(
            lambda: self.client.get_model_version(self.model_name, number), missing=UNKNOWN
        )
        if found is None:
            raise UnknownVersionError(f"{self.model_name} has no version {number}")
        return found

    def _download(self, version: ModelVersion, path: str, folder: str) -> Path:
        found = self._ask(
            lambda: self.client.download_artifacts(version.run_id, path, folder),
            missing={NOT_FOUND},
        )
        if found is None:
            raise UnusableModelError(f"version {version.number} has no stored {path}")
        return Path(found)

    def _ask[T](self, question: Callable[[], T], missing: set[str] | None = None) -> T | Any:
        from mlflow.exceptions import MlflowException

        try:
            return question()
        except MlflowException as error:
            if missing is not None and error.error_code in missing:
                return None
            raise RegistryUnavailableError(f"model registry: {error}") from error


def _version(entity: Any) -> ModelVersion:
    return ModelVersion(str(entity.version), entity.run_id or "", dict(entity.tags))


def _write(path: Path, document: Any) -> None:
    text = document if isinstance(document, str) else json.dumps(document, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
