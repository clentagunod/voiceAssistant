"""What the assistant may do in LibreOffice, read from the hand-checked list next to this file."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from voiceassist.actions.listed import Listed, read_list

_LIST = Path(__file__).with_name("office_commands.tsv")
_SWITCHES = {"on": True, "off": False}
# How other apps do the same. If one of them is in front, "copy that" is about that one.
_KEYS = {
    "Undo": "ctrl+z",
    "Redo": "ctrl+shift+z",
    "Cut": "ctrl+x",
    "Copy": "ctrl+c",
    "Paste": "ctrl+v",
    "PasteUnformatted": "ctrl+shift+v",
    "SelectAll": "ctrl+a",
    "Save": "ctrl+s",
    "SaveAs": "ctrl+shift+s",
    "Print": "ctrl+p",
    "SearchDialog": "ctrl+f",
    "Bold": "ctrl+b",
    "Italic": "ctrl+i",
    "Underline": "ctrl+u",
    "ZoomPlus": "ctrl+plus",
    "ZoomMinus": "ctrl+minus",
    "FullScreen=on": "f11",
    "FullScreen=off": "f11",
    "NewWindow": "ctrl+n",
}


@dataclass(frozen=True)
class OfficeCommand(Listed):
    """`target` is its name in saved commands, such as "Bold" or "ShowRuler=on"."""

    @property
    def drawn_at_once(self) -> bool:
        """A shape that would otherwise wait for the mouse."""
        return "+" in self.marks

    @property
    def wanted(self) -> bool | None:
        """Whether something must end up on or off, or None for ordinary commands."""
        return _SWITCHES.get(self.target.partition("=")[2]) if self._is_switch else None

    def steps(self, number: int | None = None) -> list[str]:
        """The LibreOffice commands to run, one after the other."""
        text = self.target.partition("=")[0] if self._is_switch else self.target
        return [".uno:" + step.replace("{number}", str(number)) for step in text.split(";")]

    @property
    def keys(self) -> str:
        """The keys that do this in other apps, or ""."""
        return _KEYS.get(self.target, "")

    @property
    def _is_switch(self) -> bool:
        return self.target.endswith(("=on", "=off"))


@cache
def office_commands() -> dict[str, OfficeCommand]:
    commands = {}
    for item in read_list(_LIST):
        # Its name is something to say as well, unless it needs a number.
        own = () if "{number}" in item.target else (item.label.lower(),)
        phrases = (*item.phrases, *own)
        commands[item.target] = OfficeCommand(**{**vars(item), "phrases": phrases})
    return commands
