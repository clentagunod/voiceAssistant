"""Profiles: all settings under one name, such as for an exam, to change them at once."""

import contextlib
import re
from dataclasses import dataclass
from typing import Any

from voiceassist.core.settings import PREFERENCES, SettingError, get_setting
from voiceassist.core.text import words
from voiceassist.model_list import CHOSEN_BY, LANGUAGE, find_model
from voiceassist.models import is_model_here
from voiceassist.outside import apply_outside
from voiceassist.paths import models_dir
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Entry, Shelf

PROFILES = "profile"  # the shelf in the database
PREVIOUS = "Previous"  # what this app calls the settings that it replaced
LONGEST_NAME = 40
_OUR_WORD = re.compile(r"\s+profile$", re.IGNORECASE)


@dataclass(frozen=True)
class Profile:
    name: str
    settings: dict[str, Any]


@dataclass(frozen=True)
class Change:
    """What became of the settings after a profile was chosen."""

    name: str
    problems: tuple[str, ...]  # sentences about what could not be used
    needs_restart: bool  # Some of it only counts when it starts to listen.

    def report(self, is_running: bool) -> str:
        """In words, for whoever changed it. `is_running` is the assistant."""
        parts = [f"The profile “{self.name}” is in use.", *self.problems]
        if self.needs_restart and is_running:
            parts.append("I start again for it as soon as nothing else is running.")
        return " ".join(parts)


class Profiles:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._shelf = Shelf(database, PROFILES, Profile)

    def all(self) -> list[Entry[Profile]]:
        return self._shelf.all()

    def find(self, name: str) -> Entry[Profile] | None:
        wanted = words(_without_our_word(name))
        return next((entry for entry in self.all() if words(entry.value.name) == wanted), None)

    def save(self, name: str) -> str:
        """Keep the present settings under this name, also in place of those that had it before.

        Returns the name as it is saved.
        """
        name = check_name(name)
        self._put(name, present_settings(self._database))
        return name

    def use(self, number: int) -> Change:
        """Change all settings to those of this profile.

        If the present ones have no profile, they are kept as the previous ones.
        """
        profile = self._shelf.get(number)
        if profile is None:
            raise SettingError("That profile isn't there any more")
        before = present_settings(self._database)
        is_new = not any(self.is_in_use(entry.value) for entry in self.all())
        problems, needs_restart = use_settings(self._database, profile.settings)
        if is_new:
            self._put(PREVIOUS, before)
        return Change(profile.name, tuple(problems), needs_restart)

    def remove(self, number: int) -> None:
        self._shelf.remove(number)

    def is_in_use(self, profile: Profile) -> bool:
        """Whether the settings are still the same, and none was changed afterwards."""
        present = present_settings(self._database)
        return all(present[key] == value for key, value in _known(profile.settings).items())

    def _put(self, name: str, settings: dict[str, Any]) -> None:
        profile = Profile(name, settings)
        if old := self.find(name):
            self._shelf.put(old.number, profile)
        else:
            self._shelf.add(profile)


def present_settings(database: Database) -> dict[str, Any]:
    """Everything that the user can choose, without what the app remembers by itself."""
    return {setting.key: database.get(setting.key) for setting in PREFERENCES}


def use_settings(database: Database, settings: dict[str, Any]) -> tuple[list[str], bool]:
    """Save them all, apart from what this computer doesn't have.

    Returns sentences about that, and whether some of the changes only count from the start.
    """
    wanted, before = _known(settings), present_settings(database)
    problems = _leave_out_what_is_missing(database, wanted)
    database.set_many(wanted)
    try:
        apply_outside(database)
    except OSError:
        problems.append("I couldn't change whether I start with the computer.")
    changed = (key for key, value in wanted.items() if before[key] != value)
    return problems, any(get_setting(key).needs_restart for key in changed)


def check_name(name: str) -> str:
    """The name of a profile as it is saved, or a SettingError if it can't be used."""
    name = _without_our_word(name)
    if not words(name) or "{" in name or len(name) > LONGEST_NAME:
        raise SettingError(
            f"Give the profile a name that you can say, with up to {LONGEST_NAME} letters"
        )
    if words(name) == words(PREVIOUS):
        raise SettingError(f"I use the name “{PREVIOUS}” myself. Choose another one")
    return name


def _without_our_word(name: str) -> str:
    """ "Exam profile" becomes "Exam", because the sentence is "use the exam profile"."""
    return _OUR_WORD.sub("", " ".join(name.split()))


def _leave_out_what_is_missing(database: Database, settings: dict[str, Any]) -> list[str]:
    """Otherwise, the assistant could not start any more. Says what is left out."""
    problems = []
    for job, key in {**CHOSEN_BY, "replies": "replies.model"}.items():
        model = settings.get(key)
        if model is None or is_model_here(models_dir(), model):
            continue
        del settings[key]
        if job not in (LANGUAGE, "replies") or settings.get(f"{job}.enabled"):
            name = known.name if (known := find_model(model)) else model
            problems.append(f"{name} isn't downloaded, so I keep the model that I have.")
    if settings.get("recognition.mode") == "voice":
        reason = ""
        if not any(voice.enabled for voice in database.voices()):
            reason = "I know no voices"
        elif not is_model_here(models_dir(), "recognition"):
            reason = "Voice recognition isn't downloaded"
        if reason:
            del settings["recognition.mode"]
            problems.append(f"{reason}, so “Who can give commands” stays as it is.")
    return problems


def _known(settings: dict[str, Any]) -> dict[str, Any]:
    """What this version knows of them. Another one may have saved or restored the profile."""
    known = {}
    for setting in PREFERENCES:
        if setting.key in settings:
            with contextlib.suppress(SettingError):
                known[setting.key] = setting.parse(settings[setting.key])
    return known
