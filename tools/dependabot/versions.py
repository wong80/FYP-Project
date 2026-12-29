import operator
import re
from collections.abc import Callable
from dataclasses import dataclass, field

type Part = tuple[int, int, str]
type Parse = Callable[[str], Version]

PYTHON = re.compile(
    r"""
    v?(?:(?P<epoch>\d+)!)?
    (?P<release>\d+(?:\.\d+)*)
    (?:[-_.]?(?P<stage>alpha|a|beta|b|preview|pre|c|rc)[-_.]?(?P<serial>\d*))?
    (?:-(?P<revision>\d+)|[-_.]?(?P<post>(?:post|rev|r)[-_.]?\d*))?
    (?:[-_.]?(?P<dev>dev[-_.]?\d*))?
    (?:\+(?P<local>[a-z0-9]+(?:[-_.][a-z0-9]+)*))?
    """,
    re.ASCII | re.IGNORECASE | re.VERBOSE,
)
SEMANTIC = re.compile(
    r"""
    v?(?P<release>\d+(?:\.\d+)*)
    (?:-(?P<stage>[0-9a-z-]+(?:\.[0-9a-z-]+)*))?
    (?:\+[0-9a-z.-]+)?
    """,
    re.ASCII | re.IGNORECASE | re.VERBOSE,
)
BOUND = re.compile(r"\s*(<=|>=|<|>|=)\s*([^\s<>=]+)\s*")
COMPARISONS = {
    "<": operator.lt,
    "<=": operator.le,
    "=": operator.eq,
    ">=": operator.ge,
    ">": operator.gt,
}
STAGES = {"a": 1, "alpha": 1, "b": 2, "beta": 2, "c": 3, "rc": 3, "pre": 3, "preview": 3}
DEVELOPMENT, FINAL = (0, 0, ""), (9, 0, "")
ABSENT = -1


class VersionError(ValueError):
    def __init__(self, text: str) -> None:
        super().__init__(f"not a version: {text[:80]!r}")


@dataclass(frozen=True, order=True)
class Version:
    epoch: int
    release: tuple[int, ...]
    stage: tuple[Part, ...]
    post: int
    dev: tuple[int, int]
    local: tuple[Part, ...]
    numbers: tuple[int, ...] = field(compare=False)
    text: str = field(compare=False)

    def __str__(self) -> str:
        return self.text

    @property
    def prerelease(self) -> bool:
        return self.stage != (FINAL,) or self.dev != (1, 0)


def parse_python(text: str) -> Version:
    match = PYTHON.fullmatch(text)
    if match is None:
        raise VersionError(text)
    post = match["revision"] or match["post"]
    dev = match["dev"]
    stage = FINAL
    if match["stage"]:
        stage = (STAGES[match["stage"].lower()], int(match["serial"] or 0), "")
    elif dev and not post:
        stage = DEVELOPMENT
    return _version(
        text,
        match["release"],
        epoch=int(match["epoch"] or 0),
        stage=(stage,),
        post=_serial(post) if post else ABSENT,
        dev=(0, _serial(dev)) if dev else (1, 0),
        local=tuple(
            (1, int(part), "") if part.isdigit() else (0, 0, part.lower())
            for part in re.split(r"[-_.]", match["local"] or "")
            if part
        ),
    )


def parse_semantic(text: str) -> Version:
    match = SEMANTIC.fullmatch(text)
    if match is None:
        raise VersionError(text)
    stage: tuple[Part, ...] = (FINAL,)
    if match["stage"]:
        stage = tuple(
            (0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in match["stage"].split(".")
        )
    return _version(text, match["release"], stage=stage)


def _serial(text: str) -> int:
    return int(re.sub(r"\D", "", text) or 0)


def _version(
    text: str,
    release: str,
    *,
    stage: tuple[Part, ...],
    epoch: int = 0,
    post: int = ABSENT,
    dev: tuple[int, int] = (1, 0),
    local: tuple[Part, ...] = (),
) -> Version:
    numbers = tuple(int(part) for part in release.split("."))
    significant = numbers
    while significant and significant[-1] == 0:
        significant = significant[:-1]
    return Version(epoch, significant, stage, post, dev, local, numbers, text)


def within(bounds: str, version: Version, parse: Parse) -> bool:
    inside = True
    for bound in bounds.split(","):
        match = BOUND.fullmatch(bound)
        if match is None:
            raise VersionError(bounds)
        inside = COMPARISONS[match[1]](version, parse(match[2])) and inside
    return inside


def next_limit(limit: Version, patched: Version) -> str:
    size = len(limit.numbers)
    position = max((index for index, number in enumerate(limit.numbers) if number), default=0)
    reached = (*patched.numbers, *[0] * size)
    moved = [*reached[:position], reached[position] + 1, *[0] * size]
    return ".".join(str(number) for number in moved[:size])
