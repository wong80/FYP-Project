import ast
import re
from collections import defaultdict
from collections.abc import Collection, Iterator
from pathlib import Path

from tools.policy.findings import Finding

GUARDRAILS = Path("docs/guardrails.md")
DECISIONS = Path("docs/decisions")
ROW = re.compile(r"^\|\s*(?P<id>[A-Z]\d+)\s*\|.*\|\s*(?P<status>enforced|planned)\s*\|\s*$")
DECISION = re.compile(r"^(?P<number>\d{4})-.+\.md$")
STATUS = re.compile(r"^- Status:\s*(?P<status>\w+)", re.MULTILINE)
ENFORCED, RETIRED = "enforced", "retired"


def declared_ids(root: Path) -> dict[str, str]:
    declared: dict[str, str] = {}
    table = root / GUARDRAILS
    if table.exists():
        for line in table.read_text(encoding="utf-8").splitlines():
            row = ROW.match(line)
            if row:
                declared[row["id"]] = row["status"]
    for path in sorted((root / DECISIONS).glob("*.md")):
        name = DECISION.match(path.name)
        if name is None:
            continue
        status = STATUS.search(path.read_text(encoding="utf-8"))
        accepted = status is not None and status["status"] == "accepted"
        declared[f"ADR-{name['number']}"] = ENFORCED if accepted else RETIRED
    return declared


def proven_ids(root: Path, test_files: Collection[Path]) -> dict[str, list[Finding]]:
    proofs: defaultdict[str, list[Finding]] = defaultdict(list)
    for path in test_files:
        for line, identifier in _markers(ast.parse((root / path).read_text(encoding="utf-8"))):
            proofs[identifier].append(Finding(path, line, identifier))
    return dict(proofs)


def _markers(tree: ast.AST) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "proves":
            continue
        for argument in node.args:
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                yield node.lineno, argument.value


def untraceable(root: Path, test_files: Collection[Path]) -> list[Finding]:
    declared, proofs = declared_ids(root), proven_ids(root, test_files)
    unproven = [
        Finding(_home(identifier), 1, f"{identifier} is declared enforced but no test proves it")
        for identifier, status in declared.items()
        if status == ENFORCED and identifier not in proofs
    ]
    unknown = [
        Finding(proof.path, proof.line, f"test proves unknown id '{identifier}'")
        for identifier, places in proofs.items()
        if identifier not in declared
        for proof in places
    ]
    return unproven + unknown


def _home(identifier: str) -> Path:
    return DECISIONS if identifier.startswith("ADR-") else GUARDRAILS
