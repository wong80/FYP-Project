import re
from collections.abc import Collection, Iterator
from pathlib import Path

from tools.policy.files import is_ignored
from tools.policy.findings import Finding
from tools.policy.markdown import inline_code, read_lines, slugs, without_code

LINK = re.compile(r"!?\[[^\]]*\]\((?P<target>[^)\s]+)(?:\s+\"[^\"]*\")?\)")
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.IGNORECASE)
POE = re.compile(r"\bpoe\s+(?P<name>[a-z][\w-]*)")
CHILLER = re.compile(r"(?:^|\s)chiller\s+(?P<name>[a-z][\w-]*)")
POSITION = re.compile(r"(?:::[\w\[\]-]+|:\d+(?:-\d+)?)$")
PLACEHOLDER = re.compile(r"[<>*{}$\s]")


def _read(root: Path, path: Path) -> str:
    return (root / path).read_text(encoding="utf-8")


def broken_links(root: Path, documents: Collection[Path]) -> list[Finding]:
    found = []
    for document in documents:
        for line in read_lines(_read(root, document)):
            if line.fenced:
                continue
            for link in LINK.finditer(without_code(line.text)):
                problem = _link_problem(root, document, link["target"])
                if problem:
                    found.append(Finding(document, line.number, problem))
    return found


def _link_problem(root: Path, document: Path, target: str) -> str | None:
    if EXTERNAL.match(target):
        return None
    name, _, anchor = target.partition("#")
    linked = (root / document).parent / name if name else root / document
    if not linked.exists():
        return f"broken link: {target}"
    if not anchor or linked.suffix != ".md":
        return None
    known = anchor in slugs(linked.read_text(encoding="utf-8"))
    return None if known else f"no heading for link: {target}"


def _code(root: Path, document: Path) -> Iterator[tuple[int, str]]:
    for line in read_lines(_read(root, document)):
        if line.fenced:
            yield line.number, line.text
        else:
            for code in inline_code(line.text):
                yield line.number, code


def unknown_commands(
    root: Path, documents: Collection[Path], *, tasks: Collection[str], cli: Collection[str]
) -> list[Finding]:
    known = ((POE, "poe task", tasks), (CHILLER, "chiller command", cli))
    return [
        Finding(document, number, f"unknown {kind} '{match['name']}'")
        for document in documents
        for number, code in _code(root, document)
        for pattern, kind, names in known
        for match in pattern.finditer(code)
        if match["name"] not in names
    ]


def missing_paths(
    root: Path, documents: Collection[Path], *, top_level: Collection[str]
) -> list[Finding]:
    found = []
    for document in documents:
        for line in read_lines(_read(root, document)):
            if line.fenced:
                continue
            for code in inline_code(line.text):
                mentioned = POSITION.sub("", code)
                if "/" not in mentioned or PLACEHOLDER.search(mentioned):
                    continue
                if mentioned.split("/", 1)[0] not in top_level:
                    continue
                if not (root / mentioned).exists() and not is_ignored(root, mentioned):
                    message = f"path does not exist: {mentioned}"
                    found.append(Finding(document, line.number, message))
    return found
