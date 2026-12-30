import math
from collections.abc import Iterator
from typing import Any

MISSING = "missing"


def differences(stored: Any, fresh: Any, *, tolerance: float) -> list[str]:
    before, now = dict(_leaves(stored)), dict(_leaves(fresh))
    return [
        f"{path}: stored {before.get(path, MISSING)}, now {now.get(path, MISSING)}"
        for path in sorted(before.keys() | now.keys())
        if not _same(before.get(path, MISSING), now.get(path, MISSING), tolerance)
    ]


def _leaves(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, list):
        value = dict(enumerate(value))
    if isinstance(value, dict):
        for name, child in value.items():
            yield from _leaves(child, f"{path}.{name}")
    else:
        yield path.removeprefix("."), value


def _same(before: Any, now: Any, tolerance: float) -> bool:
    if isinstance(before, float) and isinstance(now, float):
        return math.isclose(before, now, rel_tol=tolerance, abs_tol=tolerance)
    return bool(before == now)
