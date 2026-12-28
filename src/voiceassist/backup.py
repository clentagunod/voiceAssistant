"""One file with everything that the user made, to bring it back here or on another computer.

Logins are never in it, and neither are the history, the models and the files themselves.
"""

import base64
import hashlib
import json
import shutil
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from voiceassist.actions.apps import OWN_APPS, OwnApp
from voiceassist.actions.classroom import (
    CHOSEN_AT,
    CLASSES,
    CURRENT_CLASS,
    TEAMS,
    ClassList,
    Team,
)
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import FILES, NumberedFile
from voiceassist.actions.keyboard import TEXTS, SavedText
from voiceassist.actions.learning import SETTLED, WORDINGS, Settled, Wording
from voiceassist.actions.machine import known_folder
from voiceassist.actions.notes import NOTES, Note
from voiceassist.actions.records import ATTENDANCE, SCORES, Attendance, ScoreSheet
from voiceassist.actions.reminders import REMINDERS, Reminder
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.actions.timetable import TIMETABLE, Lesson
from voiceassist.core.commands import (
    Command,
    CommandError,
    load_commands,
    parse_commands,
    save_commands,
)
from voiceassist.core.settings import SettingError
from voiceassist.paths import commands_path, data_dir
from voiceassist.profiles import PROFILES, Profile, present_settings, use_settings
from voiceassist.storage.database import Database, SavedVoice
from voiceassist.system import write_whole

# The shelves that are in it. The others are private (logins) or only count for a moment.
LISTS: dict[str, type] = {
    FILES: NumberedFile,
    OWN_APPS: OwnApp,
    ROUTINES: Routine,
    PROFILES: Profile,
    REMINDERS: Reminder,
    NOTES: Note,
    CLASSES: ClassList,
    TIMETABLE: Lesson,
    ATTENDANCE: Attendance,
    SCORES: ScoreSheet,
    TEAMS: Team,
    TEXTS: SavedText,
    WORDINGS: Wording,
    SETTLED: Settled,
}
BEFORE = "before restoring.json"  # in the data folder: what the last restored backup replaced
_WHAT = "Voice Assistant backup"
_VERSION = 1  # Raise this when an older app could not read the file any more.
_MOST_BYTES = 50_000_000
_NOT_ONE = "This file is not a backup of this app."


class BackupError(RuntimeError):
    """A backup could not be saved or read. The message is a sentence for the user."""


@dataclass(frozen=True)
class Backup:
    """The contents of a file that was checked."""

    saved: datetime
    settings: dict[str, Any]
    commands: list[Command]
    actions: dict[str, bool]
    lists: dict[str, list[tuple[int, Any]]]
    voices: list[SavedVoice]


def suggested_place() -> Path:
    try:
        folder = known_folder("DOCUMENTS")
    except ActionError:
        folder = Path.home()
    return folder / f"Voice Assistant {datetime.now():%Y-%m-%d}.json"


def save_backup(database: Database, path: Path) -> None:
    try:
        commands = load_commands(commands_path())
    except CommandError as error:
        raise BackupError(f"I saved nothing. Your own commands have a mistake: {error}.") from None
    _write(database, commands, path)


def read_backup(path: Path) -> Backup:
    """Everything is checked here, so that restoring it cannot leave half of it."""
    try:
        if path.stat().st_size > _MOST_BYTES:
            raise BackupError(_NOT_ONE)
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise BackupError(f"I can't read this file: {error.strerror or error}.") from None
    except (ValueError, RecursionError):
        raise BackupError(_NOT_ONE) from None
    if not isinstance(data, dict) or data.get("what") != _WHAT:
        raise BackupError(_NOT_ONE)
    if data.get("checksum") != _checksum(data):
        raise BackupError("This backup was damaged or changed, so I don't use it.")
    try:
        if data["version"] > _VERSION:
            raise BackupError("This backup is from a newer version of this app. Update it first.")
        return Backup(
            datetime.fromisoformat(data["saved"]),
            {**data["settings"]},
            parse_commands({"commands": data["commands"]}),
            {**data["actions"]},
            {
                kind: [(number, LISTS[kind](**value)) for number, value in entries]
                for kind, entries in data["lists"].items()
                if kind in LISTS
            },
            [
                SavedVoice(**{**voice, "print": base64.b64decode(voice["print"], validate=True)})
                for voice in data["voices"]
            ],
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise BackupError(f"This backup doesn't fit this version of the app: {error}.") from None


def restore_backup(database: Database, backup: Backup) -> list[str]:
    """Put it in place of what is here, which is saved first; see BEFORE.

    Returns sentences about what could not be used on this computer. Nobody else may use the
    database meanwhile, because the numbers on its lists mean something else afterwards.
    """
    problems, now = [], datetime.now()
    lists = {
        kind: [
            (number, json.dumps(asdict(value), ensure_ascii=False))
            for number, value in entries
            if not _is_over(value, now)
        ]
        for kind, entries in backup.lists.items()
    }
    try:
        try:
            commands = load_commands(commands_path())
        except CommandError:  # Restoring may be the way to repair them, so keep what is there.
            commands, broken = [], commands_path().with_suffix(".broken")
            shutil.copyfile(commands_path(), broken)
            problems.append(f"Your own commands had a mistake. I kept them as “{broken.name}”.")
        _write(database, commands, data_dir() / BEFORE)
        database.replace(
            backup.actions,
            lists,
            backup.voices,
            lambda: save_commands(commands_path(), backup.commands),
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        raise BackupError(f"I restored nothing: {error}.") from None
    for key in (CURRENT_CLASS, CHOSEN_AT):  # That number may be another class now.
        database.reset(key)
    try:
        return problems + use_settings(database, backup.settings)[0]
    except SettingError as error:
        return [*problems, f"The settings stay as they were: {error}."]


def _write(database: Database, commands: list[Command], path: Path) -> None:
    data = {
        "what": _WHAT,
        "version": _VERSION,
        "saved": datetime.now().isoformat(timespec="seconds"),
        "settings": present_settings(database),
        "commands": [command.to_dict() for command in commands],
        "actions": database.switched_actions(),
        "lists": {
            kind: [[number, json.loads(value)] for number, value in database.entries(kind)]
            for kind in LISTS
        },
        "voices": [
            {**asdict(voice), "print": base64.b64encode(voice.print).decode()}
            for voice in database.voices()
        ],
    }
    data["checksum"] = _checksum(data)
    try:
        write_whole(path, json.dumps(data, indent=1, ensure_ascii=False) + "\n", is_private=True)
    except OSError as error:
        raise BackupError(f"I couldn't save the backup: {error.strerror or error}.") from None


def _checksum(data: dict[str, Any]) -> str:
    """Of everything else in it. Changes by hand could break the app later on."""
    rest = {key: value for key, value in data.items() if key != "checksum"}
    text = json.dumps(rest, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _is_over(value: Any, now: datetime) -> bool:
    """Whether it is a reminder that would be said right away, maybe weeks too late."""
    return isinstance(value, Reminder) and not value.repeat and value.when.at < now
