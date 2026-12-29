import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from tools.tests.dependabot.fake_github import FakeGitHub
from tools.tests.dependabot.harness import Automation
from tools.tests.dependabot.sandbox import Sandbox


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGitHub]:
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with FakeGitHub() as fake:
        yield fake


@pytest.fixture
def git_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def sandbox(git_defaults: None, tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path)


@pytest.fixture
def automation(sandbox: Sandbox, server: FakeGitHub) -> Automation:
    return Automation(sandbox, server)
