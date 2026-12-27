"""What the assistant may do on this computer besides LibreOffice, read from the list next to
this file. A target is a verb and what it is about, such as "window close". See computer.py."""

import shutil
from collections.abc import Iterator
from dataclasses import replace
from functools import cache
from pathlib import Path

from voiceassist.actions.listed import Listed, read_list

_LIST = Path(__file__).with_name("computer_commands.tsv")
_OPEN = "Open "
_SETTINGS, _WEBSITE = "settings ", "site https:"


@cache
def computer_commands() -> dict[str, Listed]:
    found = {}
    for item in read_list(_LIST):
        phrases = dict.fromkeys([*item.phrases, *_from_the_label(item)])
        found[item.target] = replace(item, phrases=tuple(phrases))
    return found


def is_here(command: Listed) -> bool:
    """Whether this computer has what it needs. The desktops differ in their settings."""
    if not command.target.startswith(_SETTINGS):
        return True
    return shutil.which(command.target.split()[1]) is not None


def _from_the_label(item: Listed) -> Iterator[str]:
    """ "Open YouTube" is something to say as well, and so is "go to YouTube"."""
    if item.label.startswith(_OPEN) and "{" not in item.target:
        yield item.label.lower()
        if item.target.startswith(_WEBSITE):
            yield f"go to {item.label.removeprefix(_OPEN).lower()}"
