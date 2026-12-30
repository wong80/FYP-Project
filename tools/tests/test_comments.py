from pathlib import Path

import pytest

from tools.policy.comments import find_comments


def lines(name: str, text: str) -> list[int]:
    return [finding.line for finding in find_comments(Path(name), text)]


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("a.py", "x = 1  # why\n", [1]),
        ("a.py", "x = '# not a comment'\n", []),
        ("a.py", '"""Module docstring."""\nx = 1\n', [1]),
        ("a.py", 'def f():\n    """Docstring."""\n    return 1\n', [2]),
        ("a.py", "class A:\n    'Docstring.'\n", [2]),
        ("a.py", "async def f():\n    'Docstring.'\n", [2]),
        ("a.py", 'def f():\n    return """text # inside"""\n', []),
        ("a.py", 'LIMIT = 3\n"""Why three."""\n', [2]),
        ("a.py", "def f():\n    x = 1\n    'why'\n    f'why {x}'\n    return x\n", [3, 4]),
        ("a.py", "#!/usr/bin/env python3\nx = 1\n", []),
        ("a.py", "x = 1\n#!/usr/bin/env python3\n", [2]),
        ("a.py", "x = y  # type: ignore\nz = 1  # noqa: F401\n", [1, 2]),
        ("a.pyi", "x: int  # why\n", [1]),
        ("a.sh", "#!/bin/sh\nset -e\n# why\necho hi # why\n", [3, 4]),
        ("a.sh", "echo \"# no\" '# no' ${#x} $# a#b\n", []),
        ("a.sh", 'echo "a\n# still a string\n"\n', []),
        ("a.sh", "psql <<'SQL'\nSELECT '--no';\n-- why\nSELECT 1; -- why\nSQL\n", [3, 4]),
        ("a.sh", "psql <<-SQL | cat\n\t-- why\n\tSQL\necho -- no\n", [2]),
        ("Dockerfile", "FROM a\n# why\nRUN b\n", [2]),
        ("service.Dockerfile", "# why\nFROM a\n", [1]),
        ("crontab", "# why\n5 * * * * chiller score\n", [1]),
        ("a.toml", "a = \"#1\"\nb = 1 # why\nc = '''\n# text\n'''\n", [2]),
        ("a.yaml", "a: 'x # y'\nb: http://h/#frag\nc: 1 # why\n# why\n", [3, 4]),
        ("a.yml", "name: don't stop\nb: 2 # why\n", [2]),
        ("a.yml", "run: |\n  echo hi\n  # why\n", [3]),
        ("a.ini", "[env]\n; why\na = b ; why\nc = http://x;y\n", [2, 3]),
        ("a.cpp", 'auto a = "// no";\nint b; // why\n/* why\nmore */\nint c;\n', [2, 3]),
        ("a.h", "char q = '\"'; int n = 1'000; // why\n", [1]),
        ("a.hpp", 'auto r = R"(// no)"; /* why */\n', [1]),
        ("a.sql", "SELECT '--no', \"--no\"; -- why\n/* why */\n", [1, 2]),
        ("a.sql", "DO $$\nBEGIN\n-- why\nEND $$;\n", [3]),
        ("a.sql", "SELECT 1--why\n", [1]),
        ("a.cpp", "int a;// why\n", [1]),
        ("a.toml", "a = 1# why\n", [1]),
        ("CMakeLists.txt", 'set(A "#no")\n# why\n', [2]),
        ("a.js", "const a = `// no`; // why\n", [1]),
        ("a.ps1", "# why\n<# why #>\n$a = '#no'\n", [1, 2]),
        (".gitignore", "# why\n*.log\n", [1]),
        (".env.example", "A=b#c\n# why\n", [2]),
        (".env.example", "A='b # c'\nB=\"b # c\"\nC=1 # why\n", [3]),
        (".clang-format", "# why\nColumnLimit: 100 # why\n", [1, 2]),
        ("a.md", "# Heading\n\n```python\nx = 1  # why\n```\n", [4]),
        ("a.md", "```bash\n# why\nls\n```\n```text\n# fine\n```\n", [2]),
        ("a.md", "- item\n\n  ```yaml\n  a: 1 # why\n  ```\n", [4]),
        ("a.md", "```bash\n# why\n```\n```bash\n# why\n```\n", [2, 5]),
        ("a.md", "```bash\n# why\n", [2]),
        ("a.py", "def f(): ...\n", []),
        ("a.sh", "ls # why", [1]),
        ("a.sh", 'echo \\" # why\n', [1]),
        ("a.sh", "echo 'a\n# no\n'\n", []),
        ("a.cpp", "int a; /* why", [1]),
        ("a.cpp", 'auto a = "\\\\"; // why\n', [1]),
        ("a.cpp", 'auto a = "open\n// why\n', [2]),
        ("a.cpp", 'auto r = R"(\n// no\n)";\n', []),
        ("a.js", "const a = `\n// no\n`;\n", []),
        ("a.toml", 'a = """\n# text\n"""\nb = "open', []),
        ("a.yaml", "'x # y': 1\nb#c: 1\nsize: 5\" # why\n", [3]),
        ("a.ps1", "$a = b#c\n", []),
        ("CMakeLists.txt", 'set(A "a\n# no")\n', []),
        (".gitignore", "a#b\n*.log # no\n", []),
        ("a.json", '{"a": "// fine"}\n', []),
        ("a.bin", "# unknown types are ignored\n", []),
    ],
)
def test_finds_comments(name: str, text: str, expected: list[int]) -> None:
    assert lines(name, text) == expected


def test_reports_the_offending_text() -> None:
    (finding,) = find_comments(Path("a.py"), "x = 1  # explain\n")
    assert finding.path == Path("a.py")
    assert "explain" in finding.message


def test_unparseable_python_is_a_finding_not_a_crash() -> None:
    (finding,) = find_comments(Path("a.py"), "x = 1\ndef (:\n")
    assert finding.line == 2
    assert "cannot parse" in finding.message
