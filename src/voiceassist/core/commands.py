"""The user's own commands: which phrases do what, and what to reply."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from voiceassist.actions.catalog import ACTIONS, TargetKind
from voiceassist.actions.computer_list import computer_commands
from voiceassist.actions.office import office_commands
from voiceassist.core.numbers import DURATION, NUMBER, find_slot, slot_of
from voiceassist.system import write_whole

_APP_PATTERN = re.compile(r"[\w.+:-]{1,200}")
_MAX_FILE_BYTES = 1_000_000


class CommandError(ValueError):
    """The user's commands have a mistake in them."""


@dataclass
class Command:
    phrases: list[str]
    action: str
    target: str = ""
    reply: str = ""
    alternatives: tuple[str, ...] = ()

    @property
    def replies(self) -> tuple[str, ...]:
        return (self.reply, *self.alternatives) if self.reply else ()

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"phrases": self.phrases, "action": self.action}
        if self.target:
            data["target"] = self.target
        if self.alternatives:
            data["replies"] = list(self.replies)
        elif self.reply:
            data["reply"] = self.reply
        return data


def starter_commands() -> list[Command]:
    """The usual slide commands, for a start."""
    return [
        Command(
            ["next", "next slide", "next slide please", "go to the next slide"],
            "presentation.next",
            reply="Next slide.",
            alternatives=("Moving on.", "Here’s the next slide."),
        ),
        Command(
            ["previous slide", "go to the previous slide", "go back"],
            "presentation.previous",
            reply="Going back.",
            alternatives=("Back one slide.", "Here’s the previous slide."),
        ),
        Command(
            ["close the presentation", "end the slideshow"],
            "presentation.close",
            reply="Closing the presentation.",
            alternatives=("Slideshow ended.", "That’s the end of the slides."),
        ),
    ]


def load_commands(path: Path) -> list[Command]:
    try:
        if path.stat().st_size > _MAX_FILE_BYTES:
            raise CommandError(f"{path.name} is too large to be a list of commands")
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return starter_commands()
    except json.JSONDecodeError as error:
        raise CommandError(f"{path.name}, line {error.lineno}: {error.msg}") from None
    except (OSError, UnicodeDecodeError, RecursionError) as error:
        raise CommandError(f"Cannot read {path.name}: {error}") from None
    return parse_commands(data)


def save_commands(path: Path, commands: Sequence[Command]) -> None:
    """Check them, then replace the file."""
    data = {"commands": [command.to_dict() for command in commands]}
    parse_commands(data)
    write_whole(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def parse_commands(data: Any) -> list[Command]:
    """Check everything and raise CommandError with a message that a teacher can act on."""
    if not isinstance(data, dict):
        raise CommandError("The file must contain one JSON object")
    raw_commands = data.get("commands", [])
    if not isinstance(raw_commands, list):
        raise CommandError("“commands” must be a list")
    commands: list[Command] = []
    owners: dict[str, int] = {}
    for number, raw in enumerate(raw_commands, start=1):
        command = _parse_command(raw, number)
        for phrase in command.phrases:
            key = phrase.casefold()
            if owners.setdefault(key, number) != number:
                raise CommandError(f"“{phrase}” is used by commands {owners[key]} and {number}")
        commands.append(command)
    return commands


def _parse_command(raw: Any, number: int) -> Command:
    where = f"Command {number}"
    if not isinstance(raw, dict):
        raise CommandError(f"{where} must be an object")
    phrases = raw.get("phrases")
    if not isinstance(phrases, list) or not phrases:
        raise CommandError(f"{where} needs at least one phrase")
    phrases = [_text(phrase, f"{where}: phrase") for phrase in phrases]
    for phrase in phrases:
        if not re.search(r"[^\W_]", phrase):
            raise CommandError(f"{where}: “{phrase}” has no words in it")
    action = raw.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise CommandError(f"{where}: unknown action “{action}”. Use one of: {', '.join(ACTIONS)}")
    target = raw.get("target", "")
    if not isinstance(target, str):
        raise CommandError(f"{where}: “target” must be text")
    if "reply" in raw and "replies" in raw:
        raise CommandError(f"{where}: use either “reply” or “replies”")
    reply = raw.get("replies", raw.get("reply", ""))
    if isinstance(reply, list):
        if not reply:
            raise CommandError(f"{where}: “replies” needs at least one reply")
        replies = list(dict.fromkeys(_text(line, f"{where}: reply") for line in reply))
    elif "replies" in raw:
        raise CommandError(f"{where}: “replies” must be a list of texts")
    elif isinstance(reply, str):
        replies = [reply.strip()]
    else:
        raise CommandError(f"{where}: “reply” must be text or a list of texts")
    _check_target(where, action, target)
    _check_slots(where, phrases, slot_for(action, target))
    if action == "assistant.say" and not replies[0]:
        raise CommandError(f"{where}: “assistant.say” needs a reply to say")
    return Command(phrases, action, target, replies[0], tuple(replies[1:]))


def _check_target(where: str, action: str, target: str) -> None:
    kind = ACTIONS[action].target
    if kind is TargetKind.NONE:
        if target:
            raise CommandError(f"{where}: “{action}” does not use a target")
    elif kind is TargetKind.OFFICE:
        if target not in office_commands():
            raise CommandError(f"{where}: “{target}” is not on the list of LibreOffice actions")
    elif kind is TargetKind.COMPUTER:
        if target not in computer_commands():
            raise CommandError(f"{where}: “{target}” is not on the list of computer actions")
    elif kind is TargetKind.APP:
        if not _APP_PATTERN.fullmatch(target):
            raise CommandError(f"{where}: “{target}” is not the name of an app")
    elif target and not find_slot(_SLOTS[kind], target):
        example = "5" if kind is TargetKind.NUMBER else "5 minutes"
        raise CommandError(f"{where}: “{target}” should be something like “{example}”")


_SLOTS = {TargetKind.NUMBER: NUMBER, TargetKind.DURATION: DURATION}


def slot_for(action: str, target: str) -> str:
    """What every phrase of this command must contain, such as "{number}", or nothing."""
    kind = ACTIONS[action].target
    if kind in (TargetKind.OFFICE, TargetKind.COMPUTER):
        return slot_of(target)
    return "" if target else _SLOTS.get(kind, "")


def _check_slots(where: str, phrases: list[str], slot: str) -> None:
    for phrase in phrases:
        for found in re.findall(r"\{.*?\}", phrase):
            if found != slot:
                raise CommandError(f"{where}: {found} in “{phrase}” does not work with this action")
        if slot and slot not in phrase:
            raise CommandError(f"{where}: write {slot} in “{phrase}” where you will say it")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CommandError(f"{name} must be text and cannot be empty")
    return value.strip()
