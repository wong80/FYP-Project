import os
import shlex
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from tools.dependabot.plan import FixError

SECONDS_TO_RUN = 600
LONGEST_EXPLANATION = 2000
NO_QUESTIONS = {"GIT_LFS_SKIP_SMUDGE": "1", "GIT_TERMINAL_PROMPT": "0"}


class CommandError(FixError):
    pass


class Runner(Protocol):
    def __call__(self, argv: Sequence[str], directory: Path) -> str: ...


def run(argv: Sequence[str], directory: Path) -> str:
    environment = {name: value for name, value in os.environ.items() if "TOKEN" not in name.upper()}
    try:
        finished = subprocess.run(
            argv,
            cwd=directory,
            env=environment | NO_QUESTIONS,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=SECONDS_TO_RUN,
            check=False,
        )
    except FileNotFoundError as error:
        raise CommandError(f"{argv[0]} is not installed") from error
    except OSError as error:
        raise CommandError(f"{argv[0]} cannot be started: {error.strerror}") from error
    except subprocess.TimeoutExpired as error:
        raise CommandError(f"{shlex.join(argv)} did not finish in {SECONDS_TO_RUN} s") from error
    if finished.returncode:
        words = (finished.stderr or finished.stdout).decode("utf-8", "replace").strip()
        raise CommandError(
            f"{shlex.join(argv)} failed with exit code {finished.returncode}: "
            f"{words[-LONGEST_EXPLANATION:]}"
        )
    return finished.stdout.decode("utf-8", "surrogateescape")
