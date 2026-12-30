import base64
import hashlib
import json
import socket
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
import requests

from firmware.tests.contract import CONTRACTS, samples

pytestmark = pytest.mark.slow

EMULATOR = (
    "https://storage.googleapis.com/firebase-preview-drop/emulator/"
    "firebase-database-emulator-v4.11.2.jar"
)
CHECKSUM = "b70d99344caf17c98b6f910fa8f6edf32a7c016cb1035e8915f70d38901eb97f"
ADMINISTRATOR = {"Authorization": "Bearer owner"}
DATABASE = {"ns": "chiller"}
KEY, READING = next(iter(samples("three-phase.json").items()))
MINE = f"/UsersData/device-a/readings/{KEY}"


@dataclass(frozen=True)
class Emulator:
    address: str

    def answers(self) -> bool:
        try:
            return requests.get(self.address, timeout=5).status_code > 0
        except requests.ConnectionError:
            return False

    def use_rules(self, text: str) -> None:
        answer = requests.put(
            f"{self.address}/.settings/rules.json",
            params=DATABASE,
            headers=ADMINISTRATOR,
            data=text.encode(),
            timeout=10,
        )
        assert answer.status_code == 200, answer.text

    def status(self, user: str | None, method: str, path: str) -> int:
        login = {"auth": signed_in_as(user)} if user else {}
        value = READING if method == "PUT" else None
        return requests.request(
            method, f"{self.address}{path}.json", params=DATABASE | login, json=value, timeout=10
        ).status_code

    def seen_by_the_service(self, path: str) -> Any:
        return requests.get(
            f"{self.address}{path}.json", params=DATABASE, headers=ADMINISTRATOR, timeout=10
        ).json()


def signed_in_as(user: str) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://securetoken.google.com/chiller",
        "aud": "chiller",
        "sub": user,
        "user_id": user,
        "auth_time": now,
        "iat": now,
        "exp": now + 3600,
    }
    parts = [json.dumps(part).encode() for part in ({"alg": "none", "typ": "JWT"}, claims)]
    return ".".join(base64.urlsafe_b64encode(part).decode().rstrip("=") for part in parts) + "."


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port: int = listener.getsockname()[1]
        return port


@pytest.fixture(scope="module")
def emulator(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Emulator]:
    program = tmp_path_factory.mktemp("emulator") / "database.jar"
    program.write_bytes(requests.get(EMULATOR, timeout=120).content)
    assert hashlib.sha256(program.read_bytes()).hexdigest() == CHECKSUM
    port = free_port()
    command = ["java", "-jar", str(program), "--host", "127.0.0.1", "--port", str(port)]
    with (program.parent / "emulator.log").open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            running = Emulator(f"http://127.0.0.1:{port}")
            deadline = time.monotonic() + 60
            while not running.answers():
                assert process.poll() is None
                assert time.monotonic() < deadline
                time.sleep(0.2)
            running.use_rules((CONTRACTS / "firebase-rules.json").read_text(encoding="utf-8"))
            yield running
        finally:
            process.terminate()
            process.wait(timeout=30)


def test_a_device_stores_its_reading_and_may_send_it_again(emulator: Emulator) -> None:
    assert emulator.status("device-a", "PUT", MINE) == 200
    assert emulator.status("device-a", "PUT", MINE) == 200
    assert emulator.seen_by_the_service(MINE) == READING


@pytest.mark.parametrize(
    ("user", "method", "path"),
    [
        (None, "GET", MINE),
        (None, "PUT", MINE),
        ("device-b", "GET", MINE),
        ("device-b", "PUT", MINE),
        ("device-a", "DELETE", MINE),
        ("device-a", "DELETE", "/UsersData/device-a"),
        ("device-a", "PUT", "/UsersData/device-a/readings"),
        ("device-a", "PUT", "/elsewhere"),
    ],
)
def test_nobody_can_do_anything_else(
    emulator: Emulator, user: str | None, method: str, path: str
) -> None:
    assert emulator.status(user, method, path) == 401
