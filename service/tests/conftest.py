from pathlib import Path

import pandas as pd
import pytest

from chiller_forecast.config import Guardrails
from service.tests.support import make_readings

DATASET = Path(__file__).resolve().parents[2] / "data" / "Combined.xlsx"


@pytest.fixture
def readings() -> pd.DataFrame:
    return make_readings()


@pytest.fixture(scope="session")
def guardrails() -> Guardrails:
    return Guardrails.load()


@pytest.fixture(scope="session")
def building_data() -> pd.DataFrame:
    return pd.read_excel(DATASET).set_index("dateTime").sort_index()
