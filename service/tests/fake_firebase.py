import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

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

    def write_account(self, path: Path) -> Path:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_key = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        account = {
            "type": "service_account",
            "client_email": "reader@example.iam.gserviceaccount.com",
            "private_key": private_key.decode(),
            "token_uri": f"{self.url}/token",
        }
        path.write_text(json.dumps(account), encoding="utf-8")
        return path


@contextmanager
def running() -> Iterator[FakeFirebase]:
    fake = FakeFirebase()
    thread = threading.Thread(target=fake.server.serve_forever, daemon=True)
    thread.start()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
    thread.join()
