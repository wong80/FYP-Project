from datetime import UTC, datetime

import pytest

from tools.dependabot.github import GitHub, GitHubError, expiry_warning, explain
from tools.dependabot.plan import FixError
from tools.tests.dependabot.fake_github import (
    ALERTS_TOKEN,
    REPOSITORY,
    ROOT,
    WORKFLOW_TOKEN,
    Answer,
    FakeGitHub,
)
from tools.tests.dependabot.samples import payload

ALERTS = ("GET", f"{ROOT}/dependabot/alerts")
NEXT = ("GET", "/repositories/1/dependabot/alerts")


def client(server: FakeGitHub, token: str = ALERTS_TOKEN) -> GitHub:
    return GitHub(server.url, REPOSITORY, token)


def failure(server: FakeGitHub, token: str = ALERTS_TOKEN) -> GitHubError:
    with pytest.raises(GitHubError) as caught:
        client(server, token).alerts()
    return caught.value


def test_every_page_of_open_alerts_is_read_in_order(server: FakeGitHub) -> None:
    server.page_size = 2
    server.alerts = [payload(number=number) for number in range(1, 6)]
    server.alerts[1]["state"] = "fixed"
    assert [alert["number"] for alert in client(server).alerts()] == [1, 3, 4, 5]
    assert [request.path for request in server.received] == [ALERTS[1], NEXT[1]]
    assert server.received[0].query == {"state": "open", "per_page": "100"}


def test_every_request_identifies_itself_and_names_the_api_version(server: FakeGitHub) -> None:
    client(server).alerts()
    headers = server.received[0].headers
    assert headers["authorization"] == f"Bearer {ALERTS_TOKEN}"
    assert headers["accept"] == "application/vnd.github+json"
    assert headers["x-github-api-version"] == "2026-03-10"
    assert headers["user-agent"] == "dependabot-auto-fix"


def test_the_token_never_goes_to_another_server(server: FakeGitHub) -> None:
    with FakeGitHub() as other:
        link = {"Link": f'<{other.url}/repositories/1/dependabot/alerts>; rel="next"'}
        server.answers[ALERTS] = Answer(200, [], link)
        with pytest.raises(FixError, match="another server"):
            client(server).alerts()
        server.answers[ALERTS] = Answer(301, {}, {"Location": f"{other.url}{ROOT}"})
        assert failure(server).status == 301
        assert other.received == []


@pytest.mark.parametrize("address", ["http://api.example.com", "ftp://api.example.com", "api"])
def test_a_token_is_only_sent_over_an_encrypted_connection(address: str) -> None:
    with pytest.raises(FixError, match="https"):
        GitHub(address, REPOSITORY, ALERTS_TOKEN)


def test_an_expired_or_revoked_token_is_named_as_such(server: FakeGitHub) -> None:
    message = explain(failure(server, "retired-token"), REPOSITORY, "https://github.com", own=True)
    assert "DEPENDABOT_ALERTS_TOKEN" in message
    assert "expired or was revoked" in message
    assert "replace" in message
    assert "lacks" not in message
    assert "personal-access-tokens/new?" in message
    assert "vulnerability_alerts=read" in message
    assert "target_name=octo" in message
    assert "retired-token" not in message


def test_a_token_without_the_permission_is_told_which_one_is_missing(server: FakeGitHub) -> None:
    error = failure(server, WORKFLOW_TOKEN)
    own = explain(error, REPOSITORY, "https://github.com", own=True)
    assert "DEPENDABOT_ALERTS_TOKEN" in own
    assert "Dependabot alerts: Read-only" in own
    assert "GitHub accepts: vulnerability_alerts=read" in own
    assert "expired" not in own
    assert not error.disabled


def test_without_an_own_token_the_owner_is_asked_to_add_one(server: FakeGitHub) -> None:
    for token in (WORKFLOW_TOKEN, "retired-token"):
        error = failure(server, token)
        message = explain(error, REPOSITORY, "https://github.com", own=False)
        assert "no DEPENDABOT_ALERTS_TOKEN secret" in message
        assert "Dependabot alerts: Read-only" in message


def test_disabled_alerts_are_not_a_missing_permission(server: FakeGitHub) -> None:
    message = "Dependabot alerts are disabled for this repository."
    server.answers[ALERTS] = Answer(403, {"message": message})
    assert failure(server).disabled


@pytest.mark.parametrize(
    ("status", "headers"),
    [
        (403, {"X-RateLimit-Remaining": "0"}),
        (429, {"Retry-After": "60"}),
        (403, {"Retry-After": "60"}),
    ],
)
def test_a_used_up_rate_limit_does_not_blame_the_token(
    server: FakeGitHub, status: int, headers: dict[str, str]
) -> None:
    server.answers[ALERTS] = Answer(status, {"message": "You have exceeded a limit"}, headers)
    message = explain(failure(server), REPOSITORY, "https://github.com", own=True)
    assert "rate limit" in message
    assert "DEPENDABOT_ALERTS_TOKEN" not in message


def test_a_repository_the_token_cannot_see_is_named(server: FakeGitHub) -> None:
    server.answers[ALERTS] = Answer(404, {"message": "Not Found"})
    message = explain(failure(server), REPOSITORY, "https://github.com", own=True)
    assert REPOSITORY in message
    assert "Repository access" in message


@pytest.mark.parametrize("body", [b"<html>Unicorn!</html>", {"message": "Server Error"}, [], None])
def test_a_server_error_is_reported_with_its_status(server: FakeGitHub, body: object) -> None:
    server.answers[ALERTS] = Answer(502, body)
    error = failure(server)
    assert "502" in explain(error, REPOSITORY, "https://github.com", own=True)
    assert not error.disabled


def test_an_unreachable_server_and_an_unreadable_answer_are_errors(server: FakeGitHub) -> None:
    server.answers[ALERTS] = Answer(200, b"<html>")
    with pytest.raises(FixError, match="answer"):
        client(server).alerts()
    with pytest.raises(FixError, match="cannot reach"):
        GitHub("http://127.0.0.1:1", REPOSITORY, ALERTS_TOKEN).alerts()


def test_pull_requests_are_found_by_their_branch(server: FakeGitHub) -> None:
    server.add_pull("dependabot/pip/requests", "closed")
    server.add_pull("dependabot/pip/flask")
    api = client(server, WORKFLOW_TOKEN)
    found = api.pull_requests("dependabot/pip/requests")
    assert [(pull.number, pull.open) for pull in found] == [(100, False)]
    assert server.received[0].query["head"] == "octo:dependabot/pip/requests"
    server.answers["GET", f"{ROOT}/pulls"] = Answer(200, server.pulls)
    assert [pull.number for pull in api.pull_requests("dependabot/pip/flask")] == [101]


def test_a_pull_request_is_opened_and_labelled(server: FakeGitHub) -> None:
    api = client(server, WORKFLOW_TOKEN)
    pull = api.open_pull_request(title="Bump", body="Why", head="fix", base="main")
    api.add_labels(pull.number, ("dependencies", "urgent"))
    assert pull.url == "https://github.com/octo/demo/pull/100"
    assert server.writes[0].body == {"title": "Bump", "body": "Why", "head": "fix", "base": "main"}
    assert server.labels == {100: ["dependencies", "urgent"]}


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("2027-01-05 08:00:00 UTC", "2027-01-05"),
        ("2027-01-05 08:00:00 -0700", "2027-01-05"),
        ("2027-06-30 08:00:00 UTC", None),
        ("soon", None),
        (None, None),
    ],
)
def test_a_token_that_expires_soon_is_announced(
    server: FakeGitHub, header: str | None, expected: str | None
) -> None:
    server.expires = header
    api = client(server)
    api.alerts()
    warning = expiry_warning(api.expires, datetime(2026, 12, 29, tzinfo=UTC))
    assert (expected in warning) if expected and warning else warning is None
    assert bool(warning) == bool(expected)
