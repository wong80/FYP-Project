import logging
from dataclasses import dataclass

import pandas as pd

from chiller_forecast.adapters.bundles import UnusableModelError
from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import Registry, RegistryUnavailableError
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.features import LOOKBACK_HOURS
from chiller_forecast.domain.forecasting import MODEL, NAIVE, NONE, Forecaster, forecast
from chiller_forecast.jobs.champion import UNAVAILABLE, champion_or_problem

log = logging.getLogger(__name__)

ALREADY_ISSUED = "already_issued"
READINGS_LATE = "readings_late"
NO_HISTORY = "no_history"


@dataclass(frozen=True)
class ScoreOutcome:
    target: pd.Timestamp
    role: str | None
    version: str | None
    predicted_kw: float | None
    delay_hours: int | None
    reason: str | None


def score(
    database: Database, registry: Registry, guardrails: Guardrails, *, now: pd.Timestamp
) -> ScoreOutcome:
    source = guardrails.training.source
    target = now.floor(HOUR) + HOUR
    already_issued = ScoreOutcome(target, None, None, None, None, ALREADY_ISSUED)
    with database.begin() as store:
        if store.has_forecast(source, target):
            return already_issued
        readings = store.readings(source, target - LOOKBACK_HOURS * HOUR, target)
    champion = champion_or_problem(registry, source)
    number = None if champion.version is None else champion.version.number
    shown = issue(readings, pd.DatetimeIndex([target]), champion.bundle, number, guardrails)
    shown = shown.assign(
        role=shown["method"].map({MODEL: "champion", NAIVE: "fallback"}),
        reason=_reasons(shown, champion.problem),
    )
    with database.begin() as store:
        store.lock(f"score {source}")
        if store.has_forecast(source, target):
            return already_issued
        store.add_forecasts(source, shown[shown["method"] != NONE])
    if champion.problem != UNAVAILABLE:
        _shadow(database, registry, guardrails, readings, target)
    outcome = _outcome(target, shown.iloc[0])
    log.info("%s", outcome)
    return outcome


def issue(
    readings: pd.DataFrame,
    targets: pd.DatetimeIndex,
    model: Forecaster | None,
    version: str | None,
    guardrails: Guardrails,
) -> pd.DataFrame:
    issued = forecast(
        readings,
        targets,
        model,
        publication_delay_hours=guardrails.publication_delay_hours(guardrails.training.source),
        max_delay_hours=guardrails.scoring.max_delay_hours,
    )
    by_model = issued["method"] == MODEL
    versions = pd.Series(NAIVE, index=issued.index, dtype=object).mask(by_model, version)
    reason = pd.Series(None, index=issued.index, dtype=object).mask(~by_model, READINGS_LATE)
    return issued.assign(model_version=versions, reason=reason)


def _reasons(shown: pd.DataFrame, problem: str | None) -> pd.Series:
    late = shown["reason"]
    explained = late if problem is None else late.where(late.isna(), problem)
    return explained.mask(shown["method"] == NONE, NO_HISTORY)


def _shadow(
    database: Database,
    registry: Registry,
    guardrails: Guardrails,
    readings: pd.DataFrame,
    target: pd.Timestamp,
) -> None:
    try:
        challenger = registry.challenger()
        if challenger is None:
            return
        bundle = registry.load(challenger)
    except (RegistryUnavailableError, UnusableModelError) as error:
        log.warning("the challenger was not scored: %s", error)
        return
    targets = pd.DatetimeIndex([target])
    logged = issue(readings, targets, bundle, challenger.number, guardrails)
    with database.begin() as store:
        by_model = logged[logged["method"] == MODEL].assign(role="challenger")
        store.add_forecasts(guardrails.training.source, by_model)


def _outcome(target: pd.Timestamp, row: pd.Series) -> ScoreOutcome:
    delay = None if pd.isna(row["delay_hours"]) else int(row["delay_hours"])
    if row["method"] == NONE:
        return ScoreOutcome(target, None, None, None, delay, row["reason"])
    return ScoreOutcome(
        target,
        row["role"],
        row["model_version"],
        float(row["predicted_kw"]),
        delay,
        None if pd.isna(row["reason"]) else row["reason"],
    )
