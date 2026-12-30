from pathlib import Path

import pytest

from tools.policy.docs import broken_links, missing_paths, unknown_commands
from tools.policy.findings import Finding


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def messages(findings: list[Finding]) -> list[str]:
    return [finding.message for finding in findings]


def test_links_must_resolve(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "README.md": "[ok](docs/a.md) [bad](docs/b.md) [web](https://example.com/x)\n",
            "docs/a.md": "[up](../README.md) ![img](missing.png)\n",
        },
    )
    found = broken_links(root, [Path("README.md"), Path("docs/a.md")])
    assert [(f.path.as_posix(), f.line) for f in found] == [("README.md", 1), ("docs/a.md", 1)]
    assert "docs/b.md" in found[0].message
    assert "missing.png" in found[1].message


def test_link_anchors_must_exist(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "a.md": "# Top\n\n[ok](#top) [ok](b.md#two-words-1st) [bad](b.md#gone) [bad](#gone)\n",
            "b.md": "## Two words: *1st*\n",
        },
    )
    found = broken_links(root, [Path("a.md")])
    assert len(found) == 2
    assert all("gone" in message for message in messages(found))


def test_links_inside_code_are_ignored(tmp_path: Path) -> None:
    root = write(tmp_path, {"a.md": "`[x](nope.md)`\n\n```text\n[x](nope.md)\n```\n"})
    assert broken_links(root, [Path("a.md")]) == []


def test_documented_commands_must_exist(tmp_path: Path) -> None:
    text = (
        "Run `uv run poe check` or `uv run poe nope`.\n\n"
        "```bash\nuv run poe test -k x\nuv run chiller train --force\nuv run chiller fly\n```\n"
        "The chiller plant and `chiller_forecast` are not commands.\n"
    )
    root = write(tmp_path, {"a.md": text})
    found = unknown_commands(root, [Path("a.md")], tasks={"check", "test"}, cli={"train"})
    assert [(f.line, f.message) for f in found] == [
        (1, "unknown poe task 'nope'"),
        (6, "unknown chiller command 'fly'"),
    ]


def test_mentioned_paths_must_exist(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "a.md": (
                "`service/x.py` `service/gone.py` `service/*.py`\n"
                "`docs/<name>.md` `a/b` `service/`\n"
            ),
            "service/x.py": "",
        },
    )
    found = missing_paths(root, [Path("a.md")], top_level={"service", "docs"})
    assert messages(found) == ["path does not exist: service/gone.py"]


@pytest.mark.parametrize("suffix", [":12", ":12-20", "::test_name"])
def test_path_mentions_may_carry_a_position(tmp_path: Path, suffix: str) -> None:
    root = write(tmp_path, {"a.md": f"`service/x.py{suffix}`\n", "service/x.py": ""})
    assert missing_paths(root, [Path("a.md")], top_level={"service"}) == []
