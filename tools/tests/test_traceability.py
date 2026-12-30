from pathlib import Path

from tools.policy.traceability import declared_ids, proven_ids, untraceable

GUARDRAILS = """# Guardrails

| ID | Rule | Status |
|---|---|---|
| D1 | Schema | enforced |
| D2 | Time | enforced |
| M1 | Alert | planned |
"""


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def adr(status: str) -> str:
    return f"# Use a thing\n\n- Status: {status}\n"


def test_ids_come_from_the_guardrail_table_and_accepted_decisions(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "docs/guardrails.md": GUARDRAILS,
            "docs/decisions/0001-use-a-thing.md": adr("accepted"),
            "docs/decisions/0002-old-thing.md": adr("superseded by 0001"),
            "docs/decisions/README.md": "# Decisions\n",
        },
    )
    assert declared_ids(root) == {
        "D1": "enforced",
        "D2": "enforced",
        "M1": "planned",
        "ADR-0001": "enforced",
        "ADR-0002": "retired",
    }


def test_proofs_are_read_from_markers_without_importing_tests(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "service/tests/test_a.py": (
                "import missing_module\nimport pytest\n\n"
                "pytestmark = pytest.mark.proves('D9')\n\n"
                "@pytest.mark.proves('D1', 'ADR-0001')\ndef test_x(): ...\n\n"
                "@pytest.mark.proves('D1')\ndef test_y(): ...\n"
            ),
        },
    )
    proofs = proven_ids(root, [Path("service/tests/test_a.py")])
    assert {key: len(value) for key, value in proofs.items()} == {"D1": 2, "ADR-0001": 1, "D9": 1}
    assert proofs["ADR-0001"][0].line == 6


def test_reports_unproven_and_unknown_ids(tmp_path: Path) -> None:
    root = write(
        tmp_path,
        {
            "docs/guardrails.md": GUARDRAILS,
            "service/tests/test_a.py": (
                "import pytest\n\n@pytest.mark.proves('D1', 'D77')\ndef test_x(): ...\n"
            ),
        },
    )
    found = untraceable(root, [Path("service/tests/test_a.py")])
    assert [finding.message for finding in found] == [
        "D2 is declared enforced but no test proves it",
        "test proves unknown id 'D77'",
    ]
