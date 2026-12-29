from collections.abc import Iterator

import pytest

from tools.tests.dependabot.fake_github import FakeGitHub


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGitHub]:
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with FakeGitHub() as fake:
        yield fake
