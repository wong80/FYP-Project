import json
from io import StringIO

import pytest

from tools.dependabot.report import Log, Outcome, Status, as_json, difference, outcome
from tools.tests.dependabot.samples import alert, target


def written(text: str, level: str | None = None, *, annotate: bool = True) -> str:
    stream = StringIO()
    Log(stream, annotate=annotate).write(text, level)
    return stream.getvalue()


@pytest.mark.parametrize(
    ("entry", "line"),
    [
        (
            outcome(Status.OPENED, target(alert()), "https://example.com/1"),
            "opened: requests in requirements.txt (alert #7): https://example.com/1",
        ),
        (
            outcome(Status.SKIPPED, target(alert(), alert(number=8)), "already fixed"),
            "skipped: requests in requirements.txt (alerts #7, #8): already fixed",
        ),
        (Outcome(Status.FAILED, (9,), "no name"), "::error::failed: alert #9: no name"),
        (
            outcome(Status.ATTENTION, target(alert()), "locked"),
            "::warning::needs attention: requests in requirements.txt (alert #7): locked",
        ),
    ],
)
def test_every_outcome_is_one_line_that_names_the_alert(entry: Outcome, line: str) -> None:
    stream = StringIO()
    Log(stream, annotate=True).write_all([entry])
    assert stream.getvalue() == f"{line}\n"


def test_annotations_keep_their_lines_and_percent_signs() -> None:
    assert written("100%\nsecond", "error") == "::error::100%25%0Asecond\n"


def test_without_the_runner_there_are_no_annotations() -> None:
    assert written("first\nsecond", "error", annotate=False) == "first\n| second\n"


def test_no_line_of_a_message_can_start_a_command_of_the_runner() -> None:
    hostile = (
        "a\n::set-output name=x::y\r\n::stop-commands::z\x1b[31m ##[group]g\u2028::add-path::p"
    )
    for level in (None, "warning"):
        text = written(hostile, level)
        assert "\r" not in text
        assert "\x1b" not in text
        assert "\u2028" not in text
        assert "##[" not in text
        commands = [line for line in text.splitlines() if line.lstrip().startswith("::")]
        assert commands == ([text.rstrip("\n")] if level else [])


def test_the_report_keeps_outside_text_as_data() -> None:
    entry = Outcome(Status.FAILED, (9,), "x\n::error::y ##[debug]z")
    text = as_json("octo/demo", [entry])
    assert json.loads(text)["failed"][0]["reason"] == entry.detail
    assert "##[" not in text
    assert not [line for line in text.splitlines() if line.lstrip().startswith("::")]


def test_a_difference_shows_line_endings_that_a_file_lacks() -> None:
    assert difference("a.txt", "one\ntwo", "one\n2") == (
        "--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n one\n-two\n"
        "\\ No newline at end of file\n+2\n\\ No newline at end of file\n"
    )
