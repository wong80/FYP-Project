import json
import subprocess
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import TracebackType
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

REPOSITORY = "octo/demo"
ROOT = f"/repos/{REPOSITORY}"
ALERTS_TOKEN, WORKFLOW_TOKEN, RETIRED = "alerts-token", "workflow-token", "retired-token"


@dataclass(frozen=True)
class Answer:
    status: int
    body: object = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Received:
    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: Any


class FakeGitHub:
    def __init__(self) -> None:
        self.alerts: list[dict[str, Any]] = []
        self.pulls: list[dict[str, Any]] = []
        self.labels: dict[int, list[str]] = {}
        self.permissions = {ALERTS_TOKEN: {"alerts"}, WORKFLOW_TOKEN: {"pulls", "labels"}}
        self.answers: dict[tuple[str, str], Answer] = {}
        self.expires: str | None = None
        self.page_size = 100
        self.remote: Path | None = None
        self.received: list[Received] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                fake._serve(self)

            def do_POST(self) -> None:
                fake._serve(self)

            def log_message(self, *arguments: object) -> None:
                del arguments

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = Thread(target=self._server.serve_forever, args=(0.01,))
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._server.shutdown()
        self._thread.join()
        self._server.server_close()

    @property
    def writes(self) -> list[Received]:
        return [request for request in self.received if request.method != "GET"]

    def add_pull(self, branch: str, state: str = "open") -> dict[str, Any]:
        number = 100 + len(self.pulls)
        pull = {
            "number": number,
            "state": state,
            "html_url": f"https://github.com/{REPOSITORY}/pull/{number}",
            "head": {"ref": branch},
        }
        self.pulls.append(pull)
        return pull

    def _serve(self, handler: BaseHTTPRequestHandler) -> None:
        target = urlsplit(handler.path)
        size = int(handler.headers.get("Content-Length") or 0)
        received = Received(
            handler.command,
            target.path,
            {name: values[0] for name, values in parse_qs(target.query).items()},
            {name.lower(): value for name, value in handler.headers.items()},
            json.loads(handler.rfile.read(size)) if size else None,
        )
        self.received.append(received)
        answer = self.answers.get((received.method, received.path)) or self._answer(received)
        content = (
            answer.body if isinstance(answer.body, bytes) else json.dumps(answer.body).encode()
        )
        handler.send_response(answer.status)
        for name, value in answer.headers.items():
            handler.send_header(name, value)
        if self.expires:
            handler.send_header("GitHub-Authentication-Token-Expiration", self.expires)
        handler.send_header("Content-Length", str(len(content)))
        handler.end_headers()
        handler.wfile.write(content)

    def _answer(self, request: Received) -> Answer:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token not in self.permissions:
            return Answer(401, {"message": "Bad credentials"})
        needed = request.path.rpartition("/")[2]
        if needed not in self.permissions[token]:
            return Answer(
                403,
                {"message": "Resource not accessible by personal access token"},
                {"X-Accepted-GitHub-Permissions": "vulnerability_alerts=read"},
            )
        match request.method, needed:
            case "GET", "alerts":
                return self._page(request)
            case "GET", "pulls":
                branch = request.query["head"].partition(":")[2]
                state = request.query["state"]
                return Answer(
                    200,
                    [
                        pull
                        for pull in self.pulls
                        if pull["head"]["ref"] == branch and state in ("all", pull["state"])
                    ],
                )
            case "POST", "pulls":
                if self.remote and not self._pushed(request.body["head"]):
                    return Answer(422, {"message": "Validation Failed: head is invalid"})
                return Answer(201, self.add_pull(request.body["head"]))
            case "POST", "labels":
                number = int(request.path.split("/")[-2])
                self.labels.setdefault(number, []).extend(request.body["labels"])
                return Answer(200, [{"name": name} for name in self.labels[number]])
        return Answer(404, {"message": "Not Found"})

    def _page(self, request: Received) -> Answer:
        opened = [alert for alert in self.alerts if alert["state"] == request.query["state"]]
        size = min(self.page_size, int(request.query["per_page"]))
        start = int(request.query.get("after", 0))
        following = f"{self.url}/repositories/1/dependabot/alerts?state=open&per_page=100"
        links = [f'<{following}&before={start}>; rel="prev"'] if start else []
        if start + size < len(opened):
            links.append(f'<{following}&after={start + size}>; rel="next"')
        return Answer(200, opened[start : start + size], {"Link": ", ".join(links)})

    def _pushed(self, branch: str) -> bool:
        command = ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"]
        return subprocess.run(command, cwd=self.remote, capture_output=True).returncode == 0
