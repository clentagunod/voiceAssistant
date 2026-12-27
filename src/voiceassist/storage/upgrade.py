"""Brings over the lessons of older versions, which had files and commands of their own."""

import json
import logging
from pathlib import Path
from typing import Any

from voiceassist.actions.files import FILES, NumberedFile, is_url
from voiceassist.core.commands import Command, CommandError, save_commands
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf

log = logging.getLogger(__name__)
_OPENED_A_FILE = {"presentation.open", "file.open", "url.open"}


def bring_over_lessons(database: Database, data: Path) -> None:
    """The files of every lesson get a number, and the active lesson's commands stay.

    This happens once. The old lesson files are only read, never changed.
    """
    destination = data / "commands.json"
    if destination.exists():
        return
    active = data / "lessons" / f"{database.get('lesson.active')}.json"
    others = (path for path in sorted((data / "lessons").glob("*.json")) if path != active)
    shelf = Shelf(database, FILES, NumberedFile)
    numbers = {entry.value.place: entry.number for entry in shelf.all()}
    for path in (active, *others):
        lesson = _read(path)
        for value in lesson["resources"].values():
            place = _place(value, path.parent)
            if place not in numbers:
                numbers[place] = shelf.add(NumberedFile(place))
        if path == active and lesson["commands"]:
            commands = [
                _convert(raw, lesson["resources"], path, numbers) for raw in lesson["commands"]
            ]
            try:
                save_commands(destination, commands)
            except (CommandError, OSError, KeyError, TypeError):
                log.exception("Could not bring over the commands of %s", path.name)


def _read(path: Path) -> dict[str, Any]:
    empty = {"resources": {}, "commands": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {key: data.get(key) or default for key, default in empty.items()}
    except (OSError, ValueError, AttributeError):
        return empty


def _place(value: str, folder: Path) -> str:
    return value if is_url(value) else str((folder / Path(value).expanduser()).resolve())


def _convert(raw: dict, resources: dict[str, str], path: Path, numbers: dict[str, int]) -> Command:
    action, target = raw["action"], raw.get("target", "")
    if action in _OPENED_A_FILE:
        action, target = "file.open", str(numbers[_place(resources[target], path.parent)])
    return Command(raw["phrases"], action, target, raw.get("reply", ""))
