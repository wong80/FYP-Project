from collections.abc import Callable, Iterable, Mapping
from pathlib import PurePosixPath

from tools.dependabot.alerts import SEVERITIES
from tools.dependabot.ecosystems import actions, go, npm, nuget, pip, uv
from tools.dependabot.plan import Alert, Files, FixError, Plan, Skip, Target, no_surprises
from tools.dependabot.requirements import normalise

PLANNERS: Mapping[str, Callable[[Target, Files], Plan | Skip]] = {
    "actions": actions.plan,
    "go": go.plan,
    "npm": npm.plan,
    "nuget": nuget.plan,
    "pip": pip.plan,
}
LOCK_FILES: Mapping[str, Callable[[str, Files], str]] = {
    "npm": npm.project_lock,
    "pip": uv.workspace_lock,
}


def plan(target: Target, files: Files) -> Plan | Skip:
    with no_surprises(target.manifest):
        if PurePosixPath(target.manifest).name == "uv.lock":
            return uv.plan(target, files)
        planner = PLANNERS.get(target.ecosystem)
        if planner is None:
            return Skip(f"the ecosystem {target.ecosystem} is not supported")
        return planner(target, files)


def split(target: Target, files: Files) -> tuple[Target | None, Target | None]:
    solved = tuple(alert for alert in target.alerts if _solves(files, alert, target.manifest))
    unsolved = tuple(alert for alert in target.alerts if alert not in solved)
    return (
        Target(target.manifest, solved) if solved else None,
        Target(target.manifest, unsolved) if unsolved else None,
    )


def group(alerts: Iterable[Alert], files: Files) -> tuple[Target, ...]:
    grouped: dict[tuple[str, str, str], list[Alert]] = {}
    for alert in sorted(alerts, key=_urgency):
        name = normalise(alert.package) if alert.ecosystem == "pip" else alert.package
        key = (alert.ecosystem, name, _fixed_in(alert, files))
        grouped.setdefault(key, []).append(alert)
    return tuple(Target(manifest, tuple(found)) for (_, _, manifest), found in grouped.items())


def _urgency(alert: Alert) -> tuple[int, int]:
    return SEVERITIES.index(alert.severity), alert.number


def _fixed_in(alert: Alert, files: Files) -> str:
    find_lock = LOCK_FILES.get(alert.ecosystem)
    try:
        with no_surprises(alert.manifest):
            return find_lock(alert.manifest, files) if find_lock else alert.manifest
    except FixError:
        return alert.manifest


def _solves(files: Files, alert: Alert, manifest: str) -> bool:
    try:
        rest = plan(Target(manifest, (alert,)), files)
    except FixError:
        return False
    return isinstance(rest, Skip) and rest.fixed
