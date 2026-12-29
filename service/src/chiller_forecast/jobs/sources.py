from pathlib import Path

import pandas as pd

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.firebase import fetch_samples
from chiller_forecast.adapters.sd_log import read_sd_log
from chiller_forecast.config import FirebaseConfig, FirebaseSettings
from chiller_forecast.domain.clock import HOUR
from chiller_forecast.domain.esp32 import hourly_readings


def from_firebase(
    database: Database,
    source: str,
    settings: FirebaseSettings,
    config: FirebaseConfig,
    now: pd.Timestamp,
) -> pd.DataFrame:
    with database.begin() as store:
        newest = store.newest_reading(source)
    since = None if newest is None else newest - config.refetch_hours * HOUR
    return hourly_readings(fetch_samples(settings, since), config, now)


def from_sd_card(path: Path, config: FirebaseConfig, now: pd.Timestamp) -> pd.DataFrame:
    return hourly_readings(read_sd_log(path), config, now)
