import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from chiller_forecast.domain.plain import to_plain


@dataclass(frozen=True)
class Example:
    at: pd.Timestamp
    mae: float


def test_everything_becomes_strict_json() -> None:
    value = {
        "result": Example(pd.Timestamp("2024-11-23 05:00"), float("nan")),
        3: [np.float64(1.5), np.int64(2), np.bool_(True), pd.NA, None, "text"],
        "path": Path("a") / "b",
        "limits": (1, float("inf")),
    }
    plain = to_plain(value)
    assert plain == {
        "result": {"at": "2024-11-23T05:00:00", "mae": None},
        "3": [1.5, 2, True, None, None, "text"],
        "path": "a/b",
        "limits": [1, None],
    }
    assert json.loads(json.dumps(plain, allow_nan=False)) == plain
