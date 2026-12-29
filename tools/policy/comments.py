import ast
import io
import re
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from tools.policy.findings import Finding


@dataclass(frozen=True)
class Quote:
    opening: str
    closing: str
    escape: str = ""
    multiline: bool = False
    anywhere: bool = True


@dataclass(frozen=True)
class Syntax:
    line_markers: tuple[str, ...] = ()
    block_markers: tuple[tuple[str, str], ...] = ()
    quotes: tuple[Quote, ...] = ()
    marker_starts_word: bool = False
    marker_starts_line: bool = False
    shebang: bool = False


DOUBLE = Quote('"', '"', escape="\\")
CHARACTER = Quote("'", "'", escape="\\", anywhere=False)
TEMPLATE = Quote("`", "`", escape="\\", multiline=True)
SLASHES = Syntax(
    line_markers=("//",),
    block_markers=(("/*", "*/"),),
    quotes=(Quote('R"(', ')"', multiline=True), DOUBLE, CHARACTER),
)
SCRIPT = Syntax(
    line_markers=("//",),
    block_markers=(("/*", "*/"),),
    quotes=(DOUBLE, Quote("'", "'", escape="\\"), TEMPLATE),
)
SHELL = Syntax(
    line_markers=("#",),
    quotes=(Quote('"', '"', escape="\\", multiline=True), Quote("'", "'", multiline=True)),
    marker_starts_word=True,
    shebang=True,
)
WHOLE_LINE = Syntax(line_markers=("#",), marker_starts_line=True)
TOML = Syntax(
    line_markers=("#",),
    quotes=(
        Quote('"""', '"""', escape="\\", multiline=True),
        Quote("'''", "'''", multiline=True),
        DOUBLE,
        Quote("'", "'"),
    ),
)
YAML = Syntax(
    line_markers=("#",),
    quotes=(Quote('"', '"', escape="\\", anywhere=False), Quote("'", "'", anywhere=False)),
    marker_starts_word=True,
)
INI = Syntax(line_markers=(";", "#"), marker_starts_word=True)
SQL = Syntax(line_markers=("--",), block_markers=(("/*", "*/"),), quotes=(Quote("'", "'"), DOUBLE))
CMAKE = Syntax(line_markers=("#",), quotes=(Quote('"', '"', escape="\\", multiline=True),))
POWERSHELL = Syntax(
    line_markers=("#",),
    block_markers=(("<#", "#>"),),
    quotes=(Quote('"', '"', escape="`"), Quote("'", "'")),
    marker_starts_word=True,
)

BY_SUFFIX = {
    ".bash": SHELL,
    ".c": SLASHES,
    ".cmake": CMAKE,
    ".cpp": SLASHES,
    ".css": Syntax(block_markers=(("/*", "*/"),), quotes=(DOUBLE,)),
    ".dockerfile": SHELL,
    ".h": SLASHES,
    ".hpp": SLASHES,
    ".ini": INI,
    ".ino": SLASHES,
    ".js": SCRIPT,
    ".jsonc": SCRIPT,
    ".mjs": SCRIPT,
    ".ps1": POWERSHELL,
    ".sh": SHELL,
    ".sql": SQL,
    ".toml": TOML,
    ".ts": SCRIPT,
    ".yaml": YAML,
    ".yml": YAML,
}
BY_NAME = {
    ".clang-format": YAML,
    ".dockerignore": WHOLE_LINE,
    ".env.example": YAML,
    ".gitattributes": WHOLE_LINE,
    ".gitignore": WHOLE_LINE,
    ".ignore": WHOLE_LINE,
    ".worktreeinclude": WHOLE_LINE,
    "CMakeLists.txt": CMAKE,
    "Dockerfile": SHELL,
    "crontab": WHOLE_LINE,
}
BY_FENCE = {
    "bash": ".sh",
    "c": ".c",
    "c++": ".cpp",
    "cpp": ".cpp",
    "ini": ".ini",
    "js": ".js",
    "powershell": ".ps1",
    "python": ".py",
    "sh": ".sh",
    "shell": ".sh",
    "sql": ".sql",
    "toml": ".toml",
    "yaml": ".yaml",
    "yml": ".yaml",
}
FENCE = re.compile(r"^(?P<indent>\s*)(?P<ticks>```+|~~~+)\s*(?P<language>[\w+#.-]*)")
HEREDOC = re.compile(
    r"<<-?(['\"]?)(?P<language>\w+)\1.*\n(?P<body>(?:.*\n)*?)\s*(?P=language)$", re.MULTILINE
)
BOUNDARY = " \t\n:,=([{!&|;"


def find_comments(path: Path, text: str) -> list[Finding]:
    if path.suffix in {".py", ".pyi"}:
        return _python_comments(path, text)
    if path.suffix == ".md":
        return list(_fenced_comments(path, text))
    syntax = BY_NAME.get(path.name) or BY_SUFFIX.get(path.suffix.lower())
    if syntax is None:
        return []
    found = [Finding(path, line, _describe(comment)) for line, comment in _Scanner(text, syntax)]
    if syntax is SHELL:
        for heredoc in HEREDOC.finditer(text):
            before = text.count("\n", 0, heredoc.start("body"))
            found += _embedded_comments(path, before, heredoc["language"], heredoc["body"])
    return found


def _describe(comment: str) -> str:
    first_line = comment.strip().splitlines()[0]
    return f"comment in code: {first_line[:80]}"


def _python_comments(path: Path, text: str) -> list[Finding]:
    try:
        tree = ast.parse(text)
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (SyntaxError, tokenize.TokenError) as error:
        return [Finding(path, getattr(error, "lineno", None) or 1, f"cannot parse: {error}")]
    found = [
        Finding(path, token.start[0], _describe(token.string))
        for token in tokens
        if token.type == tokenize.COMMENT
        and not (token.start == (1, 0) and token.string.startswith("#!"))
    ]
    found += [
        Finding(path, node.lineno, "docstring in code")
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and _is_text(node.value)
    ]
    return sorted(found)


def _is_text(value: ast.expr) -> bool:
    return isinstance(value, ast.JoinedStr) or (
        isinstance(value, ast.Constant) and isinstance(value.value, str)
    )


def _embedded_comments(path: Path, before: int, language: str, text: str) -> Iterator[Finding]:
    suffix = BY_FENCE.get(language.lower())
    if suffix is not None:
        for finding in find_comments(Path(f"fence{suffix}"), text):
            if not finding.message.startswith("cannot parse"):
                yield Finding(path, before + finding.line, finding.message)


def _fenced_comments(path: Path, text: str) -> Iterator[Finding]:
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        opening = FENCE.match(lines[index])
        index += 1
        if opening is None:
            continue
        start = index
        indent, ticks = len(opening["indent"]), opening["ticks"]
        while index < len(lines) and not lines[index].strip().startswith(ticks):
            index += 1
        body = "\n".join(line[indent:] for line in lines[start:index]) + "\n"
        yield from _embedded_comments(path, start, opening["language"], body)
        index += 1


@dataclass
class _Scanner:
    text: str
    syntax: Syntax
    position: int = 0
    line: int = 1
    found: list[tuple[int, str]] = field(default_factory=list)

    def __iter__(self) -> Iterator[tuple[int, str]]:
        if self.syntax.shebang and self.text.startswith("#!"):
            self._advance_to(self._end_of_line())
        while self.position < len(self.text):
            if not (self._block_comment() or self._line_comment() or self._quoted()):
                self._skip_plain()
        return iter(self.found)

    def _advance_to(self, position: int) -> None:
        self.line += self.text.count("\n", self.position, position)
        self.position = position

    def _end_of_line(self) -> int:
        end = self.text.find("\n", self.position)
        return len(self.text) if end == -1 else end

    def _skip_plain(self) -> None:
        escaped = self.syntax in {SHELL, CMAKE} and self.text[self.position] == "\\"
        self._advance_to(min(self.position + (2 if escaped else 1), len(self.text)))

    def _at_boundary(self) -> bool:
        return self.position == 0 or self.text[self.position - 1] in BOUNDARY

    def _marker_allowed(self) -> bool:
        before = self.text[self.text.rfind("\n", 0, self.position) + 1 : self.position]
        if self.syntax.marker_starts_line:
            return not before.strip()
        if self.syntax.marker_starts_word:
            return not before or before[-1].isspace()
        return True

    def _block_comment(self) -> bool:
        for opening, closing in self.syntax.block_markers:
            if self.text.startswith(opening, self.position):
                end = self.text.find(closing, self.position + len(opening))
                stop = len(self.text) if end == -1 else end + len(closing)
                self.found.append((self.line, self.text[self.position : stop]))
                self._advance_to(stop)
                return True
        return False

    def _line_comment(self) -> bool:
        if not self.text.startswith(self.syntax.line_markers or ("\0",), self.position):
            return False
        if not self._marker_allowed():
            return False
        stop = self._end_of_line()
        self.found.append((self.line, self.text[self.position : stop]))
        self._advance_to(stop)
        return True

    def _quoted(self) -> bool:
        for quote in self.syntax.quotes:
            if not self.text.startswith(quote.opening, self.position):
                continue
            if not quote.anywhere and not self._at_boundary():
                continue
            self._advance_to(self._closing_position(quote))
            return True
        return False

    def _closing_position(self, quote: Quote) -> int:
        cursor = self.position + len(quote.opening)
        while cursor < len(self.text):
            if quote.escape and self.text[cursor] == quote.escape:
                cursor += 2
            elif self.text.startswith(quote.closing, cursor):
                return cursor + len(quote.closing)
            elif self.text[cursor] == "\n" and not quote.multiline:
                return cursor
            else:
                cursor += 1
        return len(self.text)
