import hashlib

import numpy as np
import pandas as pd

from chiller_forecast.domain.columns import READING_COLUMNS


def fingerprint(readings: pd.DataFrame) -> str:
    seconds = pd.DatetimeIndex(readings.index).as_unit("s").asi8.astype("<i8")
    values = readings[list(READING_COLUMNS)].to_numpy(dtype="<f8")
    canonical = np.where(np.isnan(values), np.nan, values)
    return hashlib.sha256(seconds.tobytes() + canonical.tobytes()).hexdigest()
