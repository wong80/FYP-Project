import io
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tools.dependabot.__main__ import main
from tools.dependabot.commands import CommandError, run
from tools.tests.dependabot.fake_github import (
    ALERTS_TOKEN,
    REPOSITORY,
    WORKFLOW_TOKEN,
    FakeGitHub,
)
from tools.tests.dependabot.samples import payload
from tools.tests.dependabot.sandbox import Sandbox

type Effect = Callable[[Sequence[str], Path], None]


@dataclass
class PackageTools:
    effects: dict[str, Effect] = field(default_factory=dict)
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def __call__(self, argv: Sequence[str], directory: Path) -> str:
        if argv[0] == "git":
            return run(argv, directory)
        self.calls.append(tuple(argv))
        if argv[0] not in self.effects:
            raise CommandError(f"{argv[0]} is not installed")
        self.effects[argv[0]](argv, directory)
        return ""


@dataclass(frozen=True)
class Result:
    code: int
    out: str
    log: str

    @property
    def report(self) -> Any:
        return json.loads(self.out)


@dataclass
class Automation:
    sandbox: Sandbox
    server: FakeGitHub
    tools: PackageTools = field(default_factory=PackageTools)
    environment: dict[str, str] = field(default_factory=dict)
    clone: Path = field(init=False)

    def __post_init__(self) -> None:
        self.server.remote = self.sandbox.remote
        self.environment = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_API_URL": self.server.url,
            "GITHUB_REPOSITORY": REPOSITORY,
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_TOKEN": WORKFLOW_TOKEN,
            "DEPENDABOT_ALERTS_TOKEN": ALERTS_TOKEN,
        }

    def publish(self, files: Mapping[str, str | bytes], *alerts: dict[str, Any]) -> None:
        self.sandbox.publish(files)
        self.clone = self.sandbox.check_out()
        self.server.alerts = list(alerts)

    def start(self, *options: str) -> Result:
        out, log = io.StringIO(), io.StringIO()
        arguments = [f"--directory={self.clone}", *options]
        code = main(arguments, self.environment, self.tools, out, log)
        return Result(code, out.getvalue(), log.getvalue())


def npm_files() -> dict[str, str]:
    packages = {"": {}, "node_modules/minimist": {"version": "1.2.5"}}
    return {
        "web/package.json": '{"dependencies": {"minimist": "^1.2.5"}}\n',
        "web/package-lock.json": json.dumps({"lockfileVersion": 3, "packages": packages}),
        "requirements.txt": "requests==2.28.0\nflask==3.0.0\n",
    }


def minimist(**changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {"ecosystem": "npm", "manifest": "web/package-lock.json"}
    return payload("minimist", "1.2.6", **(fields | changes))


def locks(version: str) -> Effect:
    def update(argv: Sequence[str], directory: Path) -> None:
        del argv
        lock = directory / "package-lock.json"
        lock.write_text(lock.read_text().replace('"1.2.5"', f'"{version}"'))
        (directory / "node_modules").mkdir()
        (directory / "node_modules/index.js").write_text("installed")

    return update
