import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import Message
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tools.dependabot.plan import FixError

SETTING = "DEPENDABOT_ALERTS_TOKEN"
API_VERSION = "2026-03-10"
THIS_MACHINE = ("127.0.0.1", "localhost")
SECONDS_TO_WAIT = 30
WARN_BEFORE = timedelta(days=14)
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
        self.expires: datetime | None = None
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
                self.expires = _expiry(response.headers) or self.expires
                return json.load(response), response.headers
        except HTTPError as error:
            with error:
                message = _message(error.read()) or error.reason
            raise GitHubError(error.code, message, error.headers) from error
        except (OSError, HTTPException) as error:
            raise FixError(f"cannot reach {home.netloc}: {error}") from error
        except ValueError as error:
            raise FixError(f"{home.netloc} sent an answer that is not JSON") from error


def explain(error: GitHubError, repository: str, server: str, *, own: bool) -> str:
    owner = repository.partition("/")[0]
    fields = {"name": "Dependabot auto-fix", "target_name": owner, "vulnerability_alerts": "read"}
    create = f"{server}/settings/personal-access-tokens/new?{urlencode(fields)}"
    if error.limited:
        return f"The rate limit of GitHub is used up, so the next run tries again ({error})."
    if not own and error.status in (401, 403, 404):
        return (
            f"There is no {SETTING} secret, and the token of the workflow cannot read Dependabot "
            f"alerts ({error}). Create a fine-grained token for {repository} with "
            f'"Dependabot alerts: Read-only" and save it as that secret: {create}'
        )
    if error.status == 401:
        return (
            f"GitHub rejected {SETTING} ({error}). It has expired or was revoked, and such a token "
            f"cannot be renewed. Create a new one and replace the secret: {create}"
        )
    if error.status == 403:
        return (
            f"{SETTING} is valid but may not read Dependabot alerts ({error}). GitHub accepts: "
            f'{error.accepted}. Give the token {repository} and "Dependabot alerts: Read-only".'
        )
    if error.status == 404:
        return (
            f"{SETTING} is valid but cannot see {repository} ({error}). Select the repository "
            'under "Repository access" in the settings of the token.'
        )
    return f"Dependabot alerts cannot be read ({error})."


def expiry_warning(expires: datetime | None, now: datetime) -> str | None:
    if expires is None or expires - now > WARN_BEFORE:
        return None
    return f"{SETTING} expires on {expires:%Y-%m-%d}. Create a new one and replace the secret."


def _pull_request(pull: Mapping[str, Any]) -> PullRequest:
    return PullRequest(pull["number"], pull["html_url"], pull["state"] == "open")


def _message(body: bytes) -> str | None:
    try:
        answer = json.loads(body)
    except ValueError:
        return None
    return answer.get("message") if isinstance(answer, dict) else None


def _expiry(headers: Message) -> datetime | None:
    text = headers.get("GitHub-Authentication-Token-Expiration", "").replace("UTC", "+0000")
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        return None
