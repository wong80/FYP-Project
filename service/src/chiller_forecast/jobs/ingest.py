import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass

import pandas as pd

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.store import Store
from chiller_forecast.config import ValidationConfig
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.validation import (
    BatchRejectedError,
    History,
    conform,
    unseen,
    validate,
)

log = logging.getLogger(__name__)

CONTEXT = pd.Timedelta(days=28)
LONGEST_MESSAGE = 2000


@dataclass(frozen=True)
class IngestSummary:
    source: str
    received: int
    new: int
    clean: int
    quarantined: int
    gap_hours: int
    flags: int


def ingest(
    database: Database,
    source: str,
    load: Callable[[], pd.DataFrame],
    *,
    now: pd.Timestamp,
    config: ValidationConfig,
) -> IngestSummary:
    with database.begin() as store:
        run = store.start_run(source)
    try:
        batch = conform(load())
        with database.begin() as store:
            store.lock(f"ingest {source}")
            summary = _judge(store, source, run, batch, now, config)
            store.finish_run(run, "ok", _counts(summary))
    except Exception as error:
        status = "rejected" if isinstance(error, BatchRejectedError) else "failed"
        message = f"{type(error).__name__}: {error}"[:LONGEST_MESSAGE]
        with database.begin() as store:
            store.finish_run(run, status, {}, message)
        raise
    log.info("ingested %s", summary)
    return summary


def _judge(
    store: Store,
    source: str,
    run: int,
    batch: pd.DataFrame,
    now: pd.Timestamp,
    config: ValidationConfig,
) -> IngestSummary:
    if batch.empty:
        return IngestSummary(source, 0, 0, 0, 0, 0, 0)
    first, end = batch.index.min(), batch.index.max() + HOUR
    previous = store.newest_reading(source, before=first)
    start = first - CONTEXT if previous is None else min(first - CONTEXT, previous)
    history = History(store.readings(source, start, end), store.rejected(source, start, end))
    fresh = unseen(batch, history)
    verdict = validate(fresh, history=history, now=now, config=config)
    store.add_readings(source, verdict.clean)
    store.add_rejected(source, verdict.quarantine, run)
    store.add_flags(source, verdict.flags, run)
    return IngestSummary(
        source=source,
        received=len(batch),
        new=len(fresh),
        clean=len(verdict.clean),
        quarantined=len(verdict.quarantine),
        gap_hours=verdict.gap_hours,
        flags=len(verdict.flags),
    )


def _counts(summary: IngestSummary) -> dict[str, int]:
    values = asdict(summary)
    renamed = {name: values[name] for name in ("received", "new", "clean", "quarantined")}
    return {f"rows_{name}": value for name, value in renamed.items()} | {
        "gap_hours": summary.gap_hours
    }
