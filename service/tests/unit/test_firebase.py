import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

from chiller_forecast.adapters.firebase import fetch_samples
from chiller_forecast.config import FirebaseSettings
from service.tests.fake_firebase import ISSUED, FakeFirebase

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "samples"


@pytest.fixture
def access(firebase: FakeFirebase, tmp_path: Path) -> FirebaseSettings:
    account = firebase.write_account(tmp_path / "service-account.json")
    return FirebaseSettings(firebase.url + "/", "device-1", account)


def sample(name: str) -> Any:
    return json.loads((CONTRACTS / f"{name}.json").read_text(encoding="utf-8"))


def test_the_token_travels_in_a_header_and_never_in_the_address(
    firebase: FakeFirebase, access: FirebaseSettings
) -> None:
    firebase.readings = sample("three-phase")
    fetch_samples(access, None)
    assert firebase.requests
    for path, query, authorization in firebase.requests:
        assert path == "/UsersData/device-1/readings.json"
        assert authorization == f"Bearer {ISSUED}"
        assert ISSUED not in json.dumps(query)


def test_only_new_readings_are_downloaded(firebase: FakeFirebase, access: FirebaseSettings) -> None:
    firebase.readings = sample("three-phase")
    since = pd.Timestamp("2026-12-31 14:01")
    samples = fetch_samples(access, since)
    assert list(samples.index) == [since]
    assert [set(query) for _, query, _ in firebase.requests] == [
        {"orderBy", "limitToLast"},
        {"orderBy", "startAt"},
    ]
    assert firebase.requests[1][1]["startAt"] == '"1798696860"'


def test_everything_is_downloaded_when_nothing_is_stored_yet(
    firebase: FakeFirebase, access: FirebaseSettings
) -> None:
    firebase.readings = sample("three-phase")
    assert len(fetch_samples(access, None)) == 2


@pytest.mark.parametrize("as_list", [True, False])
def test_the_first_firmware_format_needs_a_full_download(
    firebase: FakeFirebase, access: FirebaseSettings, as_list: bool
) -> None:
    legacy = sample("legacy-three-phase")
    firebase.readings = legacy if as_list else {str(n): row for n, row in enumerate(legacy)}
    samples = fetch_samples(access, pd.Timestamp("2025-02-01 09:06"))
    assert len(samples) == 2
    assert firebase.requests[-1][1] == {}


def test_a_device_updated_to_the_new_firmware_continues_with_new_readings(
    firebase: FakeFirebase, access: FirebaseSettings
) -> None:
    legacy = {str(number): row for number, row in enumerate(sample("legacy-three-phase"))}
    firebase.readings = legacy | sample("three-phase")
    assert len(fetch_samples(access, None)) == 4
    assert len(fetch_samples(access, pd.Timestamp("2026-12-31 14:00"))) == 2


def test_an_empty_database_gives_no_samples(
    firebase: FakeFirebase, access: FirebaseSettings
) -> None:
    assert fetch_samples(access, None).empty


def test_a_refused_request_is_an_error_without_the_token(
    firebase: FakeFirebase, access: FirebaseSettings
) -> None:
    firebase.status = 401
    with pytest.raises(requests.HTTPError, match="401") as caught:
        fetch_samples(access, None)
    assert ISSUED not in str(caught.value)
