import re
from collections.abc import Iterator
from dataclasses import dataclass

FENCE = re.compile(r"^\s*(```+|~~~+)")
HEADING = re.compile(r"^#{1,6}\s+(?P<title>.+?)\s*#*$")
INLINE_CODE = re.compile(r"(?P<ticks>`+)(?P<code>.+?)(?P=ticks)")
NOT_IN_SLUG = re.compile(r"[^\w\- ]")


@dataclass(frozen=True)
class Line:
    number: int
    text: str
    fenced: bool


def read_lines(text: str) -> Iterator[Line]:
    closing = ""
    for number, line in enumerate(text.splitlines(), start=1):
        fence = FENCE.match(line)
        if closing:
            if fence and line.strip().startswith(closing):
                closing = ""
            else:
                yield Line(number, line, fenced=True)
        elif fence:
            closing = fence[1]
        else:
            yield Line(number, line, fenced=False)


def without_code(text: str) -> str:
    return INLINE_CODE.sub("", text)


def inline_code(text: str) -> list[str]:
    return [match["code"].strip() for match in INLINE_CODE.finditer(text)]


def slugs(text: str) -> set[str]:
    found: set[str] = set()
    for line in read_lines(text):
        heading = None if line.fenced else HEADING.match(line.text)
        if heading is None:
            continue
        slug = NOT_IN_SLUG.sub("", heading["title"].lower()).strip().replace(" ", "-")
        unique, copy = slug, 0
        while unique in found:
            copy += 1
            unique = f"{slug}-{copy}"
        found.add(unique)
    return found
