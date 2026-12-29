from pathlib import Path

import pandas as pd
import pytest
from chiller_forecast.adapters.workbook import read_workbook

from chiller_forecast.domain.columns import READING_COLUMNS
from chiller_forecast.domain.validation import BatchRejectedError

DATASET = Path(__file__).resolve().parents[3] / "data" / "Combined.xlsx"


def test_the_building_meter_export_is_read_completely() -> None:
    readings = read_workbook(DATASET)
    assert readings.shape == (7822, len(READING_COLUMNS))
    assert readings.index[0] == pd.Timestamp("2024-01-16 00:00")
    assert readings.index[-1] == pd.Timestamp("2024-12-06 23:00")
    assert readings.index.is_monotonic_increasing


def test_a_workbook_without_a_time_column_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "wrong.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    with pytest.raises(BatchRejectedError, match="dateTime"):
        read_workbook(path)
