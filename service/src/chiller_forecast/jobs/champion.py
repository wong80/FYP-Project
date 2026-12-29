import logging
from dataclasses import dataclass

from chiller_forecast.adapters.bundles import UnusableModelError
from chiller_forecast.adapters.registry import ModelVersion, Registry, RegistryUnavailableError
from chiller_forecast.domain.training import Bundle

log = logging.getLogger(__name__)

NO_CHAMPION = "no_champion"
OUTDATED = "champion_from_older_release"
OTHER_SOURCE = "champion_for_other_source"
UNUSABLE = "champion_unusable"
UNAVAILABLE = "registry_unavailable"


@dataclass(frozen=True)
class Champion:
    version: ModelVersion | None = None
    bundle: Bundle | None = None
    problem: str | None = None


def find_champion(registry: Registry, source: str) -> Champion:
    version = registry.champion()
    if version is None:
        return Champion(problem=NO_CHAMPION)
    if not version.compatible:
        return Champion(problem=OUTDATED)
    if version.tags.get("source") != source:
        return Champion(problem=OTHER_SOURCE)
    try:
        return Champion(version, registry.load(version))
    except UnusableModelError as error:
        log.warning("champion %s cannot be used: %s", version.number, error)
        return Champion(version, problem=UNUSABLE)


def champion_or_problem(registry: Registry, source: str) -> Champion:
    try:
        return find_champion(registry, source)
    except RegistryUnavailableError as error:
        log.warning("%s", error)
        return Champion(problem=UNAVAILABLE)
