from dataclasses import dataclass

import numpy as np
import pandas as pd
import yaml

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import Registry
from chiller_forecast.adapters.trainers import model_kind
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.features import build_features
from chiller_forecast.domain.fingerprint import fingerprint
from chiller_forecast.domain.training import Window, fit_bundle
from chiller_forecast.jobs.replay import chosen_version

TOLERANCE_KW = 1e-6


@dataclass(frozen=True)
class ReproduceOutcome:
    version: str
    reproduced: bool
    largest_difference_kw: float | None
    problem: str | None


def reproduce(database: Database, registry: Registry, version: str | None) -> ReproduceOutcome:
    chosen = chosen_version(registry, version)
    recorded = registry.load(chosen)
    guardrails = Guardrails.model_validate(
        yaml.safe_load(registry.document(chosen, "guardrails.yaml"))
    )
    tags, config = chosen.tags, guardrails.training
    start, end = pd.Timestamp(tags["data_start"]), pd.Timestamp(tags["data_end"])
    with database.begin() as store:
        as_of = pd.Timestamp(tags["data_as_of"])
        readings = store.readings(config.source, start, end, as_of=as_of)
    if fingerprint(readings) != tags["data_sha256"]:
        problem = "the stored readings differ from the ones the model was trained on"
        return ReproduceOutcome(chosen.number, False, None, problem)
    window = Window(start, pd.Timestamp(tags["holdout_start"]), end)
    trainer = model_kind(config.trainer).trainer(config)
    rebuilt = fit_bundle(readings, window, trainer, delays=recorded.delays, config=config)
    difference = 0.0
    for delay in recorded.delays:
        rows = build_features(readings, delay)
        gap = np.abs(recorded.predict(rows, delay) - rebuilt.predict(rows, delay))
        difference = max(difference, float(gap.max()))
    if difference <= TOLERANCE_KW:
        return ReproduceOutcome(chosen.number, True, difference, None)
    problem = f"trained on {tags['platform']} with {tags['packages']}"
    return ReproduceOutcome(chosen.number, False, difference, problem)
