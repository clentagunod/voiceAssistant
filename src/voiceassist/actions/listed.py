"""Reads the lists of actions next to this file. Every line in them was checked by hand.

    target <tab> what it does <tab> phrase|phrase <tab> casual phrase|casual phrase <tab> question

The question is asked if a phrase was said without the text or number that it needs.

"## " starts a group and "# " a remark. Marks in front of the target:
    ^  switched on unless the user chose otherwise
    !  asks first
    *  only for saved voices, or for whoever sits at the keyboard
    ~  what was said is private and never saved
    ?  the reply tells something that can't be seen, so a beep can't replace it
    +  a shape in LibreOffice that is drawn at once
"""

from dataclasses import dataclass
from pathlib import Path

_MARKS = "^!*~?+"


@dataclass(frozen=True)
class Listed:
    target: str
    group: str
    label: str
    phrases: tuple[str, ...]
    casual: tuple[str, ...] = ()  # what else people may call it, which always needs the name
    question: str = ""
    marks: str = ""

    @property
    def is_on(self) -> bool:
        return "^" in self.marks

    @property
    def asks_first(self) -> bool:
        return "!" in self.marks

    @property
    def needs_trust(self) -> bool:
        return "*" in self.marks

    @property
    def is_private(self) -> bool:
        return "~" in self.marks

    @property
    def tells(self) -> bool:
        return "?" in self.marks


def read_list(path: Path) -> list[Listed]:
    found, group = [], ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            group = line[3:]
        elif line and not line.startswith("#"):
            marked, label, *others = line.split("\t")
            said, casual, question = (*others, "", "", "")[:3]
            target = marked.lstrip(_MARKS)
            marks = marked[: len(marked) - len(target)]
            phrases = [tuple(filter(None, text.split("|"))) for text in (said, casual)]
            found.append(Listed(target, group, label, *phrases, question, marks))
    return found
