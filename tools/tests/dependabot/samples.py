from typing import Any

from tools.dependabot.plan import Alert, Plan, Skip, Target


class Tree(dict[str, str]):
    def read(self, path: str) -> str | None:
        return self.get(path)


def alert(
    package: str = "requests",
    patched: str = "2.32.4",
    *,
    number: int = 7,
    ecosystem: str = "pip",
    manifest: str = "requirements.txt",
    relationship: str = "direct",
    severity: str = "high",
    vulnerable: str | None = None,
    summary: str = "Requests leaks credentials",
) -> Alert:
    return Alert(
        number=number,
        ecosystem=ecosystem,
        package=package,
        manifest=manifest,
        relationship=relationship,
        severity=severity,
        vulnerable=vulnerable or f"< {patched}",
        patched=patched,
        advisory="GHSA-9hjg-9r4m-mvj7",
        summary=summary,
    )


def target(*alerts: Alert, manifest: str | None = None) -> Target:
    return Target(manifest or alerts[0].manifest, alerts)


def planned(outcome: Plan | Skip) -> Plan:
    assert isinstance(outcome, Plan), outcome
    return outcome


def skipped(outcome: Plan | Skip) -> Skip:
    assert isinstance(outcome, Skip), outcome
    return outcome


def after(outcome: Plan | Skip, tree: Tree) -> Tree:
    return Tree({**tree, **planned(outcome).edits})


def payload(
    package: str = "requests",
    patched: str | None = "2.32.4",
    *,
    number: int = 7,
    ecosystem: str = "pip",
    manifest: str = "requirements.txt",
    relationship: str | None = "direct",
    severity: str = "high",
    vulnerable: str | None = None,
    summary: str = "Requests leaks credentials",
    advisory: str = "GHSA-9hjg-9r4m-mvj7",
) -> dict[str, Any]:
    named = {"ecosystem": ecosystem, "name": package}
    return {
        "number": number,
        "state": "open",
        "dependency": {
            "package": named,
            "manifest_path": manifest,
            "version_requirement": "= 2.28.0",
            "scope": "runtime",
            "relationship": relationship,
        },
        "security_advisory": {"ghsa_id": advisory, "summary": summary, "severity": severity},
        "security_vulnerability": {
            "package": named,
            "severity": severity,
            "vulnerable_version_range": vulnerable or f"< {patched or '99'}",
            "first_patched_version": {"identifier": patched} if patched else None,
        },
        "html_url": f"https://github.com/octo/demo/security/dependabot/{number}",
    }
