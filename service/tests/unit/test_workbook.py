from pathlib import Path

import pandas as pd
import pytest

from chiller_forecast.adapters.workbook import read_workbook
from chiller_forecast.domain.columns import READING_COLUMNS
from chiller_forecast.domain.validation import BatchRejectedError
from service.tests.support import make_readings

DATASET = Path(__file__).resolve().parents[3] / "data" / "Combined.xlsx"


def test_the_building_meter_export_is_read_completely() -> None:
    readings = read_workbook(DATASET)
    assert readings.shape == (7822, len(READING_COLUMNS))
    assert readings.index[0] == pd.Timestamp("2024-01-16 00:00")
    assert readings.index[-1] == pd.Timestamp("2024-12-07 00:00")
    assert readings.index.is_monotonic_increasing


def test_a_workbook_without_a_time_column_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "wrong.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    with pytest.raises(BatchRejectedError, match="dateTime"):
        read_workbook(path)


def export(path: Path, times: str | None) -> pd.DatetimeIndex:
    table = make_readings(hours=48, start="2026-02-01").reset_index()
    hours = pd.DatetimeIndex(table["dateTime"])
    if times is not None:
        table["dateTime"] = hours.strftime(times)
    table.to_excel(path, index=False)
    return hours


@pytest.mark.parametrize("times", [None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M"])
def test_dates_and_unmistakable_text_are_read(tmp_path: Path, times: str | None) -> None:
    hours = export(tmp_path / "export.xlsx", times)
    assert list(read_workbook(tmp_path / "export.xlsx").index) == list(hours)


@pytest.mark.proves("D1")
@pytest.mark.parametrize("times", ["%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M", "%m/%d/%Y %I:%M %p"])
def test_text_that_could_swap_day_and_month_is_refused(tmp_path: Path, times: str) -> None:
    export(tmp_path / "export.xlsx", times)
    with pytest.raises(BatchRejectedError, match="dateTime"):
        read_workbook(tmp_path / "export.xlsx")
