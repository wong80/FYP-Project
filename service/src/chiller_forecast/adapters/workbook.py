from pathlib import Path

import pandas as pd

from chiller_forecast.domain.columns import INDEX
from chiller_forecast.domain.validation import BatchRejectedError


def read_workbook(path: Path) -> pd.DataFrame:
    table = pd.read_excel(path)
    if INDEX not in table.columns:
        raise BatchRejectedError(f"{path.name} has no {INDEX} column")
    table[INDEX] = pd.to_datetime(table[INDEX])
    return table.set_index(INDEX).sort_index()
