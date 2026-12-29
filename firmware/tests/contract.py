import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
READING = Draft202012Validator(
    json.loads((CONTRACTS / "esp32-reading.schema.json").read_text(encoding="utf-8"))
)
CARD_HEADER, *CARD_ROWS = (
    (CONTRACTS / "samples" / "sd-log.csv").read_text(encoding="utf-8").splitlines()
)
FIELDS = tuple(CARD_HEADER.split(",")[3:])


def samples(name: str) -> dict[str, dict[str, Any]]:
    text = (CONTRACTS / "samples" / name).read_text(encoding="utf-8")
    parsed: dict[str, dict[str, Any]] = json.loads(text)
    return parsed
