from pathlib import Path

import pandas as pd

from chiller_forecast.domain.columns import INDEX
from chiller_forecast.domain.validation import BatchRejectedError


def read_workbook(path: Path) -> pd.DataFrame:
    table = pd.read_excel(path)
    if INDEX not in table.columns:
        raise BatchRejectedError(f"{path.name} has no {INDEX} column")
    return table.assign(**{INDEX: _times(table[INDEX])}).set_index(INDEX).sort_index()


def _times(cells: pd.Series) -> pd.Series:
    try:
        return pd.to_datetime(cells, format="ISO8601")
    except ValueError as error:
        reason = str(error).splitlines()[0]
        raise BatchRejectedError(
            f"{INDEX} needs Excel dates or text like 2024-11-23 05:00: {reason}"
        ) from error
