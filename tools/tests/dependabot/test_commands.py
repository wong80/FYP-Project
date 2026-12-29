import json
import sys
from pathlib import Path

import pytest

from tools.dependabot.commands import CommandError, run

SHOW = "import json, os, sys; print(json.dumps([sys.argv[1:], os.getcwd(), dict(os.environ)]))"


def test_arguments_reach_the_program_as_they_are_and_no_shell_reads_them(tmp_path: Path) -> None:
    hostile = ["$(touch pwned)", "; touch pwned", "a b", "*", "`id`", "--flag=x"]
    arguments, directory, _ = json.loads(run([sys.executable, "-c", SHOW, *hostile], tmp_path))
    assert arguments == hostile
    assert Path(directory) == tmp_path.resolve()
    assert list(tmp_path.iterdir()) == []


def test_package_tools_never_see_a_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "DEPENDABOT_ALERTS_TOKEN", "npm_config_token"):
        monkeypatch.setenv(name, "hidden")
    monkeypatch.setenv("NPM_CONFIG_REGISTRY", "https://registry.example.com")
    output = run([sys.executable, "-c", SHOW], tmp_path)
    assert "hidden" not in output
    assert json.loads(output)[2]["NPM_CONFIG_REGISTRY"] == "https://registry.example.com"


def test_a_failing_program_is_an_error_with_its_own_words(tmp_path: Path) -> None:
    script = "import sys; print('resolved 3'); sys.exit('No solution found\\nbecause of x')"
    with pytest.raises(CommandError) as caught:
        run([sys.executable, "-c", script], tmp_path)
    message = str(caught.value)
    assert "exit code 1" in message
    assert "No solution found\nbecause of x" in message


def test_a_long_error_keeps_its_end(tmp_path: Path) -> None:
    script = "import sys; sys.exit('\\n'.join(f'line {n}' for n in range(5000)))"
    with pytest.raises(CommandError) as caught:
        run([sys.executable, "-c", script], tmp_path)
    assert "line 4999" in str(caught.value)
    assert len(str(caught.value)) < 3000


def test_a_missing_program_is_named(tmp_path: Path) -> None:
    with pytest.raises(CommandError, match="no-such-program is not installed"):
        run(["no-such-program", "--version"], tmp_path)


def test_a_program_that_cannot_be_started_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "tool").write_text("not a program")
    with pytest.raises(CommandError, match="tool cannot be started: Permission denied"):
        run([str(tmp_path / "tool")], tmp_path)


def test_output_is_not_translated(tmp_path: Path) -> None:
    script = r"import sys; sys.stdout.buffer.write(b'a\r\nb\xff')"
    output = run([sys.executable, "-c", script], tmp_path)
    assert output.encode("utf-8", "surrogateescape") == b"a\r\nb\xff"


def test_a_program_that_asks_a_question_gets_no_answer(tmp_path: Path) -> None:
    script = "import sys; print(repr(sys.stdin.read()))"
    assert run([sys.executable, "-c", script], tmp_path).strip() == "''"
