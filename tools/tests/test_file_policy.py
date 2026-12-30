from pathlib import Path

import pytest

from tools.policy.files import leaked_secrets, oversized


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return Path(name)


def test_large_files_need_an_explicit_exception(tmp_path: Path) -> None:
    small = write(tmp_path, "a.py", "x")
    large = write(tmp_path, "compile_commands.json", "x" * 2001)
    allowed = write(tmp_path, "data/a.xlsx", "x" * 2001)
    found = oversized(tmp_path, [small, large, allowed], limit=2000, allowed=["data/*"])
    assert [finding.path for finding in found] == [large]
    assert "2001 bytes" in found[0].message


@pytest.mark.parametrize(
    ("kind", "secret"),
    [
        ("Google API key", "AIza" + "b" * 35),
        ("private key", "-----BEGIN " + "PRIVATE KEY-----"),
        ("private key", "-----BEGIN RSA " + "PRIVATE KEY-----"),
        ("GitHub token", "ghp_" + "a" * 36),
        ("GitHub token", "github_pat_" + "a" * 40),
        ("AWS access key", "AKIA" + "Q" * 16),
        ("Firebase database URL", "https://my-real-db.asia-southeast1" + ".firebasedatabase.app"),
        ("Firebase database URL", "https://my-real-db" + ".firebaseio.com"),
    ],
)
def test_secrets_are_found_without_being_echoed(tmp_path: Path, kind: str, secret: str) -> None:
    path = write(tmp_path, "src/config.h", f'first\nconst char* value = "{secret}";\n')
    (finding,) = leaked_secrets(tmp_path, [path])
    assert (finding.path, finding.line) == (path, 2)
    assert kind in finding.message
    assert secret not in finding.message


def test_placeholders_and_binary_files_are_not_secrets(tmp_path: Path) -> None:
    placeholder = write(
        tmp_path, "a.md", "https://<project>-default-rtdb.<region>.firebasedatabase.app\n"
    )
    example = write(
        tmp_path,
        "b.h",
        "https://example-default-rtdb.firebaseio.com\n"
        "https://your-project-default-rtdb.region.firebasedatabase.app\n",
    )
    binary = Path("c.png")
    (tmp_path / binary).write_bytes(b"\x89PNG\x00\xff" + b"AIza" + b"b" * 35)
    assert leaked_secrets(tmp_path, [placeholder, example, binary]) == []
