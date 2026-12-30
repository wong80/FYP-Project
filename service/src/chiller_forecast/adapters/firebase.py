import json
from collections.abc import Mapping
from typing import Any

import pandas as pd
import requests
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from chiller_forecast.config import FirebaseSettings
from chiller_forecast.domain.clock import LOCAL_ZONE
from chiller_forecast.domain.esp32 import read_samples

SCOPES = [
    "https://www.googleapis.com/auth/firebase.database",
    "https://www.googleapis.com/auth/userinfo.email",
]
TIMEOUT_SECONDS = 60
FIRST_EPOCH_KEY = 1_000_000_000
BY_KEY = {"orderBy": json.dumps("$key")}


def fetch_samples(settings: FirebaseSettings, since: pd.Timestamp | None) -> pd.DataFrame:
    with requests.Session() as session:
        session.headers["Authorization"] = f"Bearer {_access_token(settings)}"
        address = f"{settings.database_url.rstrip('/')}/UsersData/{settings.user_id}/readings.json"
        newest = _get(session, address, BY_KEY | {"limitToLast": "1"})
        if since is None or not _keyed_by_epoch(newest):
            payload = _get(session, address, {})
        else:
            start = int(since.tz_localize(LOCAL_ZONE).timestamp())
            payload = _get(session, address, BY_KEY | {"startAt": json.dumps(str(start))})
    return read_samples(payload.values() if isinstance(payload, dict) else payload or [])


def _keyed_by_epoch(newest: Any) -> bool:
    return isinstance(newest, dict) and all(
        key.isdigit() and int(key) >= FIRST_EPOCH_KEY for key in newest
    )


def _get(session: requests.Session, address: str, query: Mapping[str, str]) -> Any:
    response = session.get(address, params=query, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def _access_token(settings: FirebaseSettings) -> str:
    load: Any = service_account.Credentials.from_service_account_file
    credentials = load(settings.credentials_file, scopes=SCOPES)
    credentials.refresh(Request())
    token: str = credentials.token
    return token
