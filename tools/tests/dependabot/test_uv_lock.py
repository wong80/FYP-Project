import os
import tarfile
import tomllib
import zipfile
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path

import pytest

from tools.dependabot.commands import run
from tools.tests.dependabot.harness import Automation
from tools.tests.dependabot.samples import payload

ROOT = """\
[project]
name = "root"
version = "1.0"
requires-python = ">=3.12"
dependencies = ["service"]

[tool.uv.workspace]
members = ["service"]

[tool.uv.sources]
service = { workspace = true }
"""
LOCAL_WHEELS = '\n[tool.uv]\nno-index = true\nfind-links = ["wheels"]\n'
MEMBER = """\
[project]
name = "service"
version = "1.0"
requires-python = ">=3.12"
dependencies = ["{requirement}"]
"""

METADATA = """
[[tool.uv.dependency-metadata]]
name = "source-only"
version = "1.0"
requires-dist = []
"""
BACKEND = """\
from pathlib import Path

Path({trace!r}).touch()


def prepare_metadata_for_build_wheel(folder, settings=None):
    info = Path(folder) / "source_only-{version}.dist-info"
    info.mkdir()
    lines = ["Metadata-Version: 2.1", "Name: source-only", "Version: {version}", ""]
    (info / "METADATA").write_text("\\n".join(lines))
    return info.name
"""


def source_only(version: str, trace: Path) -> bytes:
    build = '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
    files = {
        "PKG-INFO": f"Metadata-Version: 1.2\nName: source-only\nVersion: {version}\n",
        "pyproject.toml": build,
        "backend.py": BACKEND.format(trace=str(trace), version=version),
    }
    content = BytesIO()
    with tarfile.open(fileobj=content, mode="w:gz") as archive:
        for name, text in files.items():
            entry = tarfile.TarInfo(f"source_only-{version}/{name}")
            entry.size = len(text.encode())
            archive.addfile(entry, BytesIO(text.encode()))
    return content.getvalue()


def wheel(name: str, version: str, *requirements: str) -> bytes:
    info = f"{name}-{version}.dist-info"
    lines = [f"Name: {name}", f"Version: {version}", *(f"Requires-Dist: {r}" for r in requirements)]
    content = BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr(f"{info}/METADATA", "\n".join(["Metadata-Version: 2.1", *lines, ""]))
        archive.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
        archive.writestr(f"{info}/RECORD", "")
    return content.getvalue()


def lock(folder: Path, files: dict[str, str | bytes], *pins: str) -> str:
    for path, content in files.items():
        file = folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content if isinstance(content, bytes) else content.encode())
    options = [option for pin in pins for option in ("--upgrade-package", pin)]
    run(["uv", "lock", *options], folder)
    return (folder / "uv.lock").read_text()


def versions(content: bytes) -> dict[str, str]:
    return {entry["name"]: entry["version"] for entry in tomllib.loads(content.decode())["package"]}


def real_uv(argv: Sequence[str], directory: Path) -> None:
    run(argv, directory)


def check_fixes(automation: Automation, pull_requests: dict[str, dict[str, str]]) -> None:
    automation.tools.effects["uv"] = real_uv
    result = automation.start()
    assert result.code == 0, result.log
    assert automation.sandbox.branches() == {"main", *pull_requests}
    for branch, expected in pull_requests.items():
        found = versions(automation.sandbox.read(branch, "uv.lock"))
        assert {name: found[name] for name in expected} == expected
        automation.sandbox.git(automation.clone, "fetch", "--quiet", "origin", branch)
        automation.sandbox.git(automation.clone, "checkout", "--quiet", "FETCH_HEAD")
        run(["uv", "lock", "--check"], automation.clone)


@pytest.fixture
def clean_uv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("UV_FROZEN", "UV_LOCKED", "UV_NO_INDEX", "UV_OFFLINE", "VIRTUAL_ENV"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "cache"))


def test_the_real_uv_fixes_direct_and_transitive_packages_offline(
    automation: Automation, clean_uv: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in [name for name in os.environ if name.startswith("UV_") and "CACHE" not in name]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("UV_OFFLINE", "1")
    files: dict[str, str | bytes] = {
        "pyproject.toml": ROOT + LOCAL_WHEELS,
        "service/pyproject.toml": MEMBER.format(requirement="direct>=1.0,<2"),
    }
    for version in ("1.0", "1.1", "1.2", "2.0"):
        files[f"wheels/direct-{version}-py3-none-any.whl"] = wheel(
            "direct", version, "transitive>=1,<3"
        )
        files[f"wheels/transitive-{version}-py3-none-any.whl"] = wheel("transitive", version)
    files["uv.lock"] = lock(tmp_path / "first", files, "direct==1.0", "transitive==1.0")
    automation.publish(
        files,
        payload("direct", "1.1", manifest="uv.lock", number=1),
        payload("transitive", "1.1", manifest="uv.lock", relationship="transitive", number=2),
    )
    check_fixes(
        automation,
        {
            "dependabot/pip/direct": {"direct": "1.1", "transitive": "1.0"},
            "dependabot/pip/transitive": {"direct": "1.0", "transitive": "1.1"},
        },
    )
    assert automation.sandbox.changed("dependabot/pip/direct") == {
        "service/pyproject.toml": "M",
        "uv.lock": "M",
    }
    assert automation.sandbox.changed("dependabot/pip/transitive") == {"uv.lock": "M"}
    member = automation.sandbox.read("dependabot/pip/direct", "service/pyproject.toml")
    assert b'"direct>=1.1,<2"' in member


def test_the_real_uv_keeps_one_version_per_python(
    automation: Automation, clean_uv: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("UV_OFFLINE", "1")
    old, new = "direct>={},<2; python_version < '3.13'", "direct>={}; python_version >= '3.13'"
    member = MEMBER.format(requirement=f'{old}", "{new}')
    files: dict[str, str | bytes] = {
        "pyproject.toml": ROOT + LOCAL_WHEELS,
        "service/pyproject.toml": member.format("1.0", "2.0"),
    }
    for version in ("1.0", "2.0"):
        files[f"wheels/direct-{version}-py3-none-any.whl"] = wheel("direct", version)
    files["uv.lock"] = lock(tmp_path / "first", files)
    for version in ("1.1", "2.1"):
        files[f"wheels/direct-{version}-py3-none-any.whl"] = wheel("direct", version)
    automation.publish(
        files,
        payload("direct", "1.1", manifest="uv.lock", number=1),
        payload("direct", "2.1", manifest="uv.lock", number=2, vulnerable=">= 2.0, < 2.1"),
    )
    check_fixes(automation, {"dependabot/pip/direct": {}})
    fixed = automation.sandbox.read("dependabot/pip/direct", "uv.lock").decode()
    locked = [p["version"] for p in tomllib.loads(fixed)["package"] if p["name"] == "direct"]
    assert sorted(locked) == ["1.1", "2.1"]
    changed = automation.sandbox.read("dependabot/pip/direct", "service/pyproject.toml")
    assert changed.decode() == member.format("1.1", "2.1")


def test_a_conflict_that_uv_finds_is_reported_in_its_own_words(
    automation: Automation, clean_uv: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("UV_OFFLINE", "1")
    files: dict[str, str | bytes] = {
        "pyproject.toml": ROOT + LOCAL_WHEELS,
        "service/pyproject.toml": MEMBER.format(requirement="direct>=1.0"),
        "wheels/direct-1.0-py3-none-any.whl": wheel("direct", "1.0", "transitive<2"),
        "wheels/transitive-1.0-py3-none-any.whl": wheel("transitive", "1.0"),
        "wheels/transitive-2.0-py3-none-any.whl": wheel("transitive", "2.0"),
    }
    files["uv.lock"] = lock(tmp_path / "first", files)
    automation.publish(
        files, payload("transitive", "2.0", manifest="uv.lock", relationship="transitive")
    )
    automation.tools.effects["uv"] = real_uv
    result = automation.start()
    assert result.code == 1
    assert "No solution found" in result.log
    assert automation.sandbox.branches() == {"main"}


@pytest.mark.proves("ADR-0010")
@pytest.mark.parametrize(
    ("declared", "needs", "code"),
    [(True, "source-only", 0), (True, "source-only>=2", 1), (False, "source-only", 1)],
)
def test_code_of_a_package_without_a_wheel_never_runs(
    automation: Automation,
    clean_uv: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    declared: bool,
    needs: str,
    code: int,
) -> None:
    monkeypatch.setenv("UV_OFFLINE", "1")
    trace = tmp_path / "the-code-ran"
    files: dict[str, str | bytes] = {
        "pyproject.toml": ROOT + LOCAL_WHEELS + METADATA * declared,
        "service/pyproject.toml": MEMBER.format(requirement="direct>=1.0"),
        "wheels/direct-1.0-py3-none-any.whl": wheel("direct", "1.0", "source-only"),
        "wheels/direct-1.1-py3-none-any.whl": wheel("direct", "1.1", needs),
        "wheels/source_only-1.0.tar.gz": source_only("1.0", trace),
        "wheels/source_only-2.0.tar.gz": source_only("2.0", trace),
    }
    files["uv.lock"] = lock(tmp_path / "first", files, "direct==1.0", "source-only==1.0")
    assert trace.exists() is not declared
    trace.unlink(missing_ok=True)
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "empty-cache"))
    automation.publish(files, payload("direct", "1.1", manifest="uv.lock"))
    automation.tools.effects["uv"] = real_uv
    result = automation.start()
    assert not trace.exists()
    assert result.code == code, result.log
    assert ("dependabot/pip/direct" in automation.sandbox.branches()) is (code == 0)


@pytest.mark.slow
def test_the_real_uv_fixes_packages_from_the_public_index(
    automation: Automation, clean_uv: None, tmp_path: Path
) -> None:
    files: dict[str, str | bytes] = {
        "pyproject.toml": ROOT,
        "service/pyproject.toml": MEMBER.format(requirement="requests>=2.31,<3"),
    }
    files["uv.lock"] = lock(tmp_path / "first", files, "requests==2.31.0", "urllib3==2.2.1")
    automation.publish(
        files,
        payload("requests", "2.32.4", manifest="uv.lock", number=1),
        payload("urllib3", "2.2.2", manifest="uv.lock", relationship="transitive", number=2),
    )
    check_fixes(
        automation,
        {
            "dependabot/pip/requests": {"requests": "2.32.4", "urllib3": "2.2.1"},
            "dependabot/pip/urllib3": {"requests": "2.31.0", "urllib3": "2.2.2"},
        },
    )
