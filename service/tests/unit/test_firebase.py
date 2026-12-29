import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest
import requests
from chiller_forecast.adapters.firebase import fetch_samples
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from chiller_forecast.config import FirebaseSettings

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "samples"
ISSUED = "short-lived-token"


class FakeFirebase:
    def __init__(self) -> None:
        self.readings: Any = None
        self.requests: list[tuple[str, dict[str, str], str | None]] = []
        self.status = 200
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers["Content-Length"]))
                self.reply(200, {"access_token": ISSUED, "expires_in": 3600})

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                query = {key: values[0] for key, values in parse_qs(url.query).items()}
                fake.requests.append((url.path, query, self.headers.get("Authorization")))
                self.reply(fake.status, fake.select(query))

            def reply(self, status: int, body: Any) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def select(self, query: dict[str, str]) -> Any:
        if not query or self.readings is None:
            return self.readings
        assert query["orderBy"] == '"$key"'
        table = self.readings
        if isinstance(table, list):
            table = {str(key): value for key, value in enumerate(table) if value is not None}
        keys = sorted(table, key=int)
        if "startAt" in query:
            keys = [key for key in keys if int(key) >= int(json.loads(query["startAt"]))]
        if "limitToLast" in query:
            keys = keys[-int(query["limitToLast"]) :]
        return {key: table[key] for key in keys} or None


@pytest.fixture
def firebase() -> Iterator[FakeFirebase]:
    fake = FakeFirebase()
    thread = threading.Thread(target=fake.server.serve_forever, daemon=True)
    thread.start()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
    thread.join()


@pytest.fixture(scope="session")
def private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def access(firebase: FakeFirebase, private_key: str, tmp_path: Path) -> FirebaseSettings:
    credentials = tmp_path / "service-account.json"
    account = {
        "type": "service_account",
        "client_email": "reader@example.iam.gserviceaccount.com",
        "private_key": private_key,
        "token_uri": f"{firebase.url}/token",
    }
    credentials.write_text(json.dumps(account), encoding="utf-8")
    return FirebaseSettings(firebase.url + "/", "device-1", credentials)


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
