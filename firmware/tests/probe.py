import json
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hypothesis import settings

QUICK = settings(deadline=None, max_examples=60)


@dataclass(frozen=True)
class Probe:
    program: Path

    def ask(self, questions: Iterable[str]) -> list[dict[str, Any]]:
        result = subprocess.run(
            [str(self.program)],
            input="".join(f"{question}\n" for question in questions),
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return [json.loads(line) for line in result.stdout.rstrip("\n").split("\n")]

    def ask_one(self, question: str) -> dict[str, Any]:
        (answer,) = self.ask([question])
        return answer
