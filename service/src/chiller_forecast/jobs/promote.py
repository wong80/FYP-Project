import logging

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import Registry

log = logging.getLogger(__name__)


def promote(database: Database, registry: Registry, version: str, *, reason: str) -> str | None:
    registry.load(registry.version(version))
    previous = registry.promote(version)
    with database.begin() as store:
        detail = {"reason": reason, "previous_champion": previous}
        store.record_event("promoted", registry.model_name, version, detail)
    log.info("version %s is now the champion, previously %s", version, previous)
    return previous
