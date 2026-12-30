import logging
from dataclasses import dataclass

import pandas as pd

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import ModelVersion, Registry
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR, hourly_range
from chiller_forecast.domain.columns import TARGET
from chiller_forecast.domain.features import LOOKBACK_HOURS
from chiller_forecast.domain.forecasting import NONE
from chiller_forecast.jobs.score import issue

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReplayOutcome:
    version: str
    start: pd.Timestamp
    end: pd.Timestamp
    forecasts: int
    mae_kw: float | None
    reason: str | None = None


def replay(
    database: Database,
    registry: Registry,
    guardrails: Guardrails,
    start: pd.Timestamp,
    end: pd.Timestamp,
    *,
    version: str | None = None,
) -> ReplayOutcome:
    source = guardrails.training.source
    chosen = chosen_version(registry, version)
    bundle = registry.load(chosen)
    trained_on = chosen.tags["source"]
    if trained_on != source:
        raise LookupError(f"version {chosen.number} was trained on {trained_on}, not on {source}")
    unknown_from = pd.Timestamp(chosen.tags["holdout_start"])
    first = max(start, unknown_from)
    with database.begin() as store:
        readings = store.readings(source, first - LOOKBACK_HOURS * HOUR, end)
        newest = readings.index.max() + HOUR if len(readings) else first
        targets = hourly_range(first, min(end, newest))
        issued = issue(readings, targets, bundle, chosen.number, guardrails)
        issued = issued[issued["method"] != NONE].assign(role="replay")
        written = store.replace_replay(source, first, end, issued)
    error = (readings[TARGET].reindex(issued.index) - issued["predicted_kw"]).abs().mean()
    log.info("replayed %s hours with version %s", written, chosen.number)
    return ReplayOutcome(
        chosen.number,
        first,
        end,
        written,
        None if pd.isna(error) else float(error),
        None if written else _why_nothing(start, end, unknown_from),
    )


def _why_nothing(start: pd.Timestamp, end: pd.Timestamp, unknown_from: pd.Timestamp) -> str:
    if end <= start:
        return "the end is not after the start"
    if end <= unknown_from:
        return f"the model knows this period; it can be replayed from {unknown_from} on"
    return "there are no readings to forecast from"


def chosen_version(registry: Registry, number: str | None) -> ModelVersion:
    if number is not None:
        return registry.version(number)
    champion = registry.champion()
    if champion is None:
        raise LookupError("there is no champion yet; train a model or name a version")
    return champion
