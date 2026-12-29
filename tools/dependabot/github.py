import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from email.message import Message
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tools.dependabot.plan import FixError

API_VERSION = "2026-03-10"
THIS_MACHINE = ("127.0.0.1", "localhost")
SECONDS_TO_WAIT = 30
NEXT_PAGE = re.compile(r'<([^<>]+)>\s*;\s*rel="next"')


class GitHubError(FixError):
    def __init__(self, status: int, message: str, headers: Message) -> None:
        super().__init__(f"{status} {message}")
        self.status = status
        self.disabled = status == 403 and "disabled" in message.lower()
        self.limited = status == 429 or (
            status == 403
            and (headers.get("X-RateLimit-Remaining") == "0" or "Retry-After" in headers)
        )
        self.accepted = headers.get("X-Accepted-GitHub-Permissions", "not reported")


@dataclass(frozen=True)
class PullRequest:
    number: int
    url: str
    open: bool


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *arguments: object, **named: object) -> None:
        del arguments, named


class _EncryptedRequest(Request):
    def __init__(self, url: str, **options: Any) -> None:
        parts = urlsplit(url)
        local = parts.scheme == "http" and parts.hostname in THIS_MACHINE
        if parts.scheme != "https" and not local:
            raise FixError(f"a token is only sent over https, not to {url!r}")
        super().__init__(url, **options)


class GitHub:
    def __init__(self, api: str, repository: str, token: str) -> None:
        self._root = f"{api.rstrip('/')}/repos/{repository}"
        self._owner = repository.partition("/")[0]
        self._headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "dependabot-auto-fix",
            "X-GitHub-Api-Version": API_VERSION,
        }
        self._opener = build_opener(_NoRedirects)
        _EncryptedRequest(self._root)

    def alerts(self) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        url = f"{self._root}/dependabot/alerts?state=open&per_page=100"
        while url:
            page, headers = self._call("GET", url)
            alerts += page
            following = NEXT_PAGE.search(headers.get("Link", ""))
            url = following[1] if following else ""
        return alerts

    def pull_requests(self, branch: str) -> list[PullRequest]:
        query = urlencode({"state": "all", "head": f"{self._owner}:{branch}", "per_page": 100})
        pulls, _ = self._call("GET", f"{self._root}/pulls?{query}")
        return [_pull_request(pull) for pull in pulls if pull["head"]["ref"] == branch]

    def open_pull_request(self, *, title: str, body: str, head: str, base: str) -> PullRequest:
        fields = {"title": title, "body": body, "head": head, "base": base}
        pull, _ = self._call("POST", f"{self._root}/pulls", fields)
        return _pull_request(pull)

    def add_labels(self, number: int, labels: tuple[str, ...]) -> None:
        self._call("POST", f"{self._root}/issues/{number}/labels", {"labels": labels})

    def _call(
        self, method: str, url: str, fields: Mapping[str, object] | None = None
    ) -> tuple[Any, Message]:
        address, home = urlsplit(url), urlsplit(self._root)
        if (address.scheme, address.netloc) != (home.scheme, home.netloc):
            raise FixError(f"GitHub sent a link to another server: {address.netloc}")
        data = json.dumps(fields).encode() if fields else None
        request = _EncryptedRequest(url, data=data, method=method, headers=self._headers)
        try:
            with self._opener.open(request, timeout=SECONDS_TO_WAIT) as response:
                return json.load(response), response.headers
        except HTTPError as error:
            with error:
                message = _message(error.read()) or error.reason
            raise GitHubError(error.code, message, error.headers) from error
        except (OSError, HTTPException) as error:
            raise FixError(f"cannot reach {home.netloc}: {error}") from error
        except ValueError as error:
            raise FixError(f"{home.netloc} sent an answer that is not JSON") from error


def explain(error: GitHubError, repository: str) -> str:
    if error.limited:
        return f"The rate limit of GitHub is used up, so the next run tries again ({error})."
    if error.status == 401:
        return f"GitHub rejected the token in GITHUB_TOKEN ({error})."
    if error.status in (403, 404):
        return (
            f"The token in GITHUB_TOKEN may not read the Dependabot alerts of {repository} "
            f"({error}). GitHub accepts: {error.accepted}. Add `vulnerability-alerts: read` to "
            'the permissions of the workflow, or give a personal token "Dependabot alerts: '
            'Read-only".'
        )
    return f"The Dependabot alerts of {repository} cannot be read ({error})."


def _pull_request(pull: Mapping[str, Any]) -> PullRequest:
    return PullRequest(pull["number"], pull["html_url"], pull["state"] == "open")


def _message(body: bytes) -> str | None:
    try:
        answer = json.loads(body)
    except ValueError:
        return None
    return answer.get("message") if isinstance(answer, dict) else None
