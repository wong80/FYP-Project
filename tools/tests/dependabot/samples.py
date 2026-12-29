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
