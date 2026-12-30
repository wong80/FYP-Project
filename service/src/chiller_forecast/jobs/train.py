import logging
import platform
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass, field
from importlib.metadata import version as package_version
from typing import Any

import pandas as pd

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import ModelVersion, Registry, TrainingRecord
from chiller_forecast.adapters.trainers import model_kind
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.columns import TARGET
from chiller_forecast.domain.evaluation import Metrics
from chiller_forecast.domain.fingerprint import fingerprint
from chiller_forecast.domain.gates import Gate, judge, passed
from chiller_forecast.domain.training import Bundle, Window, examine, fit_bundle, window_problem
from chiller_forecast.jobs.champion import Champion, find_champion
from chiller_forecast.jobs.promote import promote

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrainOutcome:
    status: str
    reason: str
    version: str | None = None
    metrics: Mapping[str, float] = field(default_factory=dict)
    gates: Collection[Mapping[str, Any]] = ()


@dataclass(frozen=True)
class TrainingData:
    readings: pd.DataFrame
    window: Window
    as_of: pd.Timestamp


def train(
    database: Database,
    registry: Registry,
    guardrails: Guardrails,
    *,
    git_sha: str = "unknown",
    force: bool = False,
) -> TrainOutcome:
    try:
        data, obstacle = _collect(database, registry, guardrails, force=force)
        if data is None:
            return _skip(database, registry, obstacle)
        return _train(database, registry, guardrails, data, git_sha)
    except Exception as error:
        detail = {"error": f"{type(error).__name__}: {error}"}
        with database.begin() as store:
            store.record_event("failed", registry.model_name, None, detail)
        raise


def served_delays(guardrails: Guardrails) -> range:
    first = guardrails.publication_delay_hours(guardrails.training.source)
    return range(first, guardrails.scoring.max_delay_hours + 1)


def _collect(
    database: Database, registry: Registry, guardrails: Guardrails, *, force: bool
) -> tuple[TrainingData | None, str]:
    config = guardrails.training
    previous = registry.newest()
    with database.begin() as store:
        store.lock_readings(config.source)
        newest = store.newest_reading(config.source)
        if newest is None:
            return None, f"no readings from {config.source}"
        end = newest + HOUR
        if previous is not None and previous.tags["source"] == config.source and not force:
            since = pd.Timestamp(previous.tags["data_end"])
            new_hours = len(store.readings(config.source, since))
            if new_hours < config.min_new_hours:
                return None, f"{new_hours} new clean hours, need {config.min_new_hours}"
        oldest = end - pd.Timedelta(days=config.max_history_days)
        readings, as_of = store.readings(config.source, oldest, end), store.clock()
    window = Window.ending(end, readings.index[0], config)
    problem = window_problem(
        readings.index,
        window,
        min_completeness=guardrails.validation.min_completeness,
        min_training_hours=config.min_training_hours,
    )
    return (TrainingData(readings, window, as_of), "") if problem is None else (None, problem)


def _train(
    database: Database,
    registry: Registry,
    guardrails: Guardrails,
    data: TrainingData,
    git_sha: str,
) -> TrainOutcome:
    champion = find_champion(registry, guardrails.training.source)
    bundle = fit_bundle(
        data.readings,
        data.window,
        model_kind(guardrails.training.trainer).trainer(guardrails.training),
        delays=served_delays(guardrails),
        config=guardrails.training,
    )
    by_delay = {
        delay: _examine(data, bundle, delay, guardrails) for delay in served_delays(guardrails)
    }
    usual = served_delays(guardrails).start
    metrics = by_delay[usual]
    rival = None
    if champion.bundle is not None:
        rival = _examine(data, champion.bundle, usual, guardrails)
    highest = float(data.readings[TARGET].max())
    gates = judge(metrics, rival, highest, guardrails.gates)
    record = _record(guardrails, data, by_delay, metrics, rival, gates, git_sha)
    version = registry.register(bundle, record)
    with database.begin() as store:
        store.lock(f"champion of {registry.model_name}")
        return _decide(database, registry, guardrails, champion, version, metrics, gates)


def _examine(data: TrainingData, model: Bundle, delay: int, guardrails: Guardrails) -> Metrics:
    return examine(
        data.readings,
        data.window,
        model,
        publication_delay_hours=delay,
        max_delay_hours=guardrails.scoring.max_delay_hours,
    )


def _record(
    guardrails: Guardrails,
    data: TrainingData,
    by_delay: Mapping[int, Metrics],
    metrics: Metrics,
    rival: Metrics | None,
    gates: list[Gate],
    git_sha: str,
) -> TrainingRecord:
    config, window = guardrails.training, data.window
    kind = model_kind(config.trainer)
    packages = [kind.package, "numpy", "pandas"]
    return TrainingRecord(
        trainer=config.trainer,
        parameters=config.model_dump(mode="json", exclude={"lightgbm", "mljar"})
        | getattr(config, config.trainer).model_dump(mode="json"),
        metrics=metrics.flat()
        | {f"delay_{delay}_mae": result.mae for delay, result in by_delay.items()}
        | ({} if rival is None else {f"champion_{k}": v for k, v in rival.flat().items()}),
        tags={
            "source": config.source,
            "data_start": str(window.start),
            "holdout_start": str(window.holdout_start),
            "data_end": str(window.end),
            "data_as_of": data.as_of.isoformat(),
            "data_sha256": fingerprint(data.readings),
            "git_sha": git_sha,
            "platform": " ".join(
                [platform.system(), platform.machine(), "Python", platform.python_version()]
            ),
            "packages": " ".join(f"{name}=={package_version(name)}" for name in packages),
            "gates_passed": str(passed(gates)).lower(),
        },
        documents={
            "guardrails.yaml": guardrails.to_yaml(),
            "gates.json": [asdict(gate) for gate in gates],
        },
    )


def _decide(
    database: Database,
    registry: Registry,
    guardrails: Guardrails,
    champion: Champion,
    version: ModelVersion,
    metrics: Metrics,
    gates: list[Gate],
) -> TrainOutcome:
    config, verdict = guardrails.training, [asdict(gate) for gate in gates]
    detail = {"run_id": version.run_id, "metrics": metrics.flat(), "gates": verdict}
    first = champion.version is None
    status, reason = "challenger", "passed every gate, waiting for approval"
    if not passed(gates):
        failed = ", ".join(gate.id for gate in gates if not gate.passed)
        status, reason = "rejected", f"failed {failed}"
    elif champion.version is not None and champion.bundle is None:
        reason = "passed every gate, but the champion could not be read for comparison"
    elif find_champion(registry, config.source).version != champion.version:
        reason = "passed every gate, but the champion changed during the training"
    elif (first and config.auto_promote_first_model) or (not first and config.auto_promote):
        status, reason = "promoted", "passed every gate"
    event = "rejected" if status == "rejected" else "trained"
    with database.begin() as store:
        store.record_event(event, registry.model_name, version.number, detail | {"reason": reason})
    if status == "challenger":
        registry.propose(version.number)
    if status == "promoted":
        promote(database, registry, version.number, reason=reason)
    log.info("version %s: %s (%s)", version.number, status, reason)
    return TrainOutcome(status, reason, version.number, metrics.flat(), verdict)


def _skip(database: Database, registry: Registry, reason: str) -> TrainOutcome:
    with database.begin() as store:
        store.record_event("skipped", registry.model_name, None, {"reason": reason})
    log.info("training skipped: %s", reason)
    return TrainOutcome("skipped", reason)
