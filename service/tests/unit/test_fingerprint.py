import numpy as np
import pandas as pd
import pytest

from chiller_forecast.domain.columns import ENERGY, READING_COLUMNS, TARGET
from chiller_forecast.domain.fingerprint import fingerprint

INDEX = pd.date_range("2024-03-04", periods=3, freq="h")
KNOWN = "b391d08114113da1208bd5bc5a315586aae39d02f45b6e2758380c7aad36e879"


def readings(**changes: list[float]) -> pd.DataFrame:
    values = {name: [1.5, 2.25, float(n)] for n, name in enumerate(READING_COLUMNS)}
    return pd.DataFrame(values | {ENERGY: [np.nan] * 3} | changes, index=INDEX)


def test_the_same_readings_have_the_same_fingerprint_on_every_machine() -> None:
    assert (
        fingerprint(readings())
        == "b391d08114113da1208bd5bc5a315586aae39d02f45b6e2758380c7aad36e879"
    )


@pytest.mark.parametrize(
    "same",
    [
        readings().set_axis(INDEX.as_unit("ns")),
        readings()[list(reversed(READING_COLUMNS))],
        readings(**{ENERGY: [-np.nan] * 3}),
        readings().assign(comment="ignored"),
    ],
)
def test_how_readings_are_held_in_memory_does_not_matter(same: pd.DataFrame) -> None:
    assert fingerprint(same) == fingerprint(readings())


@pytest.mark.parametrize(
    "other",
    [
        readings(**{TARGET: [1.5, 2.25, 0.001]}),
        readings(**{ENERGY: [np.nan, np.nan, 0.0]}),
        readings().iloc[:2],
        readings().set_axis(INDEX + pd.Timedelta(hours=1)),
    ],
)
def test_any_other_reading_changes_the_fingerprint(other: pd.DataFrame) -> None:
    assert fingerprint(other) != fingerprint(readings())
