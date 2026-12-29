import csv
import io
from pathlib import Path

import pandas as pd

from chiller_forecast.domain.esp32 import samples_in
from chiller_forecast.domain.validation import BatchRejectedError


def read_sd_log(path: Path) -> pd.DataFrame:
    text = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
    rows = list(csv.reader(io.StringIO(text)))
    header = next((n for n, row in enumerate(rows) if "timestamp" in _names(row)), None)
    if header is None:
        raise BatchRejectedError(f"{path.name} has no header with a timestamp column")
    names = _names(rows[header])
    records = [dict(zip(names, row, strict=False)) for row in rows[header + 1 :] if row]
    return samples_in(pd.DataFrame.from_records(records, columns=names))


def _names(row: list[str]) -> list[str]:
    return [cell.strip().lower() for cell in row]
