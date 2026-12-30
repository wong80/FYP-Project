from pathlib import Path

import pytest

from tools.policy.files import is_ignored, leaked_secrets, oversized

REPOSITORY = Path(__file__).resolve().parents[2]


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return Path(name)


def test_large_files_need_an_explicit_exception(tmp_path: Path) -> None:
    small = write(tmp_path, "a.py", "x" * 2000)
    large = write(tmp_path, "compile_commands.json", "x" * 2001)
    allowed = write(tmp_path, "data/a.xlsx", "x" * 2001)
    found = oversized(tmp_path, [small, large, allowed], limit=2000, allowed=["data/*"])
    assert [(finding.path, finding.line) for finding in found] == [(large, 1)]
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


@pytest.mark.parametrize(
    "name",
    [
        ".env",
        "service/.env",
        "deploy/firebase-service-account.json",
        "my-project.service-account.json",
        "firmware/include/secrets.h",
        "Old System/ESP 32/include/secrets.h",
    ],
)
def test_a_private_file_that_git_can_see_is_reported_by_its_name(tmp_path: Path, name: str) -> None:
    path = write(tmp_path, name, "campus-word\n")
    (finding,) = leaked_secrets(tmp_path, [path])
    assert (finding.path, finding.line) == (path, 1)
    assert "private file" in finding.message
    assert "campus-word" not in finding.message


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "deploy/firebase-service-account.json",
        "firmware/include/secrets.h",
        "firmware/.pio/libdeps/a.cpp",
        "Single Phase System/ESP 32/include/secrets.h",
        "Three Phase System/ESP 32/include/secrets.h",
        "Three Phase System/ESP 32/.pio/libdeps/a.cpp",
    ],
)
def test_git_ignores_private_files_in_the_folders_of_the_first_version_too(path: str) -> None:
    assert is_ignored(REPOSITORY, path)
