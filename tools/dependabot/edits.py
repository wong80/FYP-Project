from collections.abc import Callable, Mapping
from dataclasses import dataclass

from tools.dependabot.plan import Files, FixError, Target
from tools.dependabot.versions import Version

type Change = Callable[[str], str]
type Editor = Callable[[str, str, Change], str]

BYTE_ORDER_MARK = "\ufeff"


@dataclass(frozen=True)
class Raised:
    old: str
    text: str
    before: str | None
    lifted: bool = False

    @property
    def changed(self) -> bool:
        return self.text != self.old


@dataclass(frozen=True)
class Changes:
    raised: tuple[Raised, ...]
    edits: Mapping[str, str]

    @property
    def before(self) -> str | None:
        return next((entry.before for entry in self.raised if entry.changed and entry.before), None)

    @property
    def notes(self) -> tuple[str, ...]:
        return tuple(
            f"The range `{entry.old.strip()}` did not allow the patched version, "
            f"so it is now `{entry.text.strip()}`."
            for entry in self.raised
            if entry.lifted
        )


def change_files(
    target: Target,
    files: Files,
    editors: Mapping[str, Editor],
    raise_range: Callable[[str, Version], Raised],
) -> Changes:
    raised: list[Raised] = []
    edits: dict[str, str] = {}

    def change(written: str) -> str:
        raised.append(raise_range(written, target.patched))
        return raised[-1].text

    for path, edit in editors.items():
        content = files.read(path)
        if content is None:
            continue
        text = content.removeprefix(BYTE_ORDER_MARK)
        try:
            edited = edit(text, target.package, change)
        except (FixError, ValueError) as error:
            raise FixError(f"{path}: {error}") from error
        if edited != text:
            edits[path] = content.removesuffix(text) + edited
    return Changes(tuple(raised), edits)
