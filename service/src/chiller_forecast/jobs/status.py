from typing import Any

import pandas as pd

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import Registry
from chiller_forecast.config import Guardrails
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.plain import to_plain
from chiller_forecast.jobs.champion import UNAVAILABLE, champion_or_problem

RECENT_EVENTS = 5


def status(
    database: Database, registry: Registry, guardrails: Guardrails, *, now: pd.Timestamp
) -> dict[str, Any]:
    with database.begin() as store:
        sources = store.newest_readings()
        report: dict[str, Any] = {
            "sources": [
                source | {"age_hours": round((now - source["newest"]) / HOUR, 1)}
                for source in sources
            ],
            "ingest_runs": store.latest_runs(),
            "latest_forecast": store.latest_forecast(),
            "model_events": store.recent_events(RECENT_EVENTS),
        }
    champion = champion_or_problem(registry, guardrails.training.source)
    challenger = None if champion.problem == UNAVAILABLE else registry.challenger()
    report["champion"] = {
        "version": None if champion.version is None else champion.version.number,
        "problem": champion.problem,
    }
    report["challenger"] = None if challenger is None else challenger.number
    plain: dict[str, Any] = to_plain(report)
    return plain
