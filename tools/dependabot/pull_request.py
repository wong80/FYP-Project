import re
import shlex

from tools.dependabot.plan import Alert, Plan, Target


def branch_name(alert: Alert) -> str:
    package = re.sub(r"[^A-Za-z0-9._-]", "-", alert.package)
    return f"dependabot/{alert.ecosystem}/{re.sub(r'\.{2,}|\.$|\.(?=lock$)', '-', package)}"


def title(target: Target, changes: Plan) -> str:
    origin = f" from {changes.before}" if changes.before else ""
    return f"Bump {target.package}{origin} to {target.patched}"


def labels(extra: str) -> tuple[str, ...]:
    wanted = ["dependencies", *(label.strip() for label in extra.split(","))]
    return tuple(dict.fromkeys(label for label in wanted if label))


def describe(target: Target, changes: Plan, link: str) -> str:
    numbers = [
        f"[#{alert.number}]({link}/security/dependabot/{alert.number})" for alert in target.alerts
    ]
    newest = max(target.alerts, key=lambda alert: alert.version)
    paragraphs = [
        f"Fixes Dependabot alert{'s' if len(numbers) > 1 else ''} {', '.join(numbers)}.",
        "\n".join(f"**{alert.severity}**: {_code(alert.summary)}" for alert in target.alerts),
        f"Bumps [{target.package}](https://github.com/advisories/{newest.advisory}) "
        f"to `{target.patched}` in {_code(target.manifest)}.",
        *changes.notes,
        "\n".join(
            f"- Ran {_code(shlex.join(command.argv))} in {_code(command.directory)}"
            for command in changes.commands
        ),
        f"---\n*Created automatically by [auto-fix-alert]({link}) workflow.*",
    ]
    return "\n\n".join(paragraph for paragraph in paragraphs if paragraph)


def _code(text: str) -> str:
    plain = " ".join(text.split()) or "no summary"
    fence = "`" * (1 + max(map(len, re.findall("`+", plain)), default=0))
    space = " " if len(fence) > 1 else ""
    return f"{fence}{space}{plain}{space}{fence}"
