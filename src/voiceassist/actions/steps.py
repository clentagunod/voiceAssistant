"""Checks the steps of a routine while it is written, so that none of them fails in class."""

from collections.abc import Sequence

import numpy as np

from voiceassist.actions.library import MY_ROUTINES, Item, Library
from voiceassist.actions.routines import ROUTINES, waiting_time
from voiceassist.core.commands import Command, slot_for
from voiceassist.core.matcher import Candidate, Matcher

_EXACT, _EXACT_BEFORE_TEXT = 1, 0.9  # what the matcher gives if every fixed word is right
_WORTH_A_HINT = 0.6
_NO_NESTING = "A routine can't start another routine."


class Steps:
    def __init__(self, library: Library, own: Sequence[Command]) -> None:
        self._library = library
        # A step must be written the way it is listed. So this one only looks at the spelling, and
        # the model that knows what words mean does not have to be loaded.
        self._matcher = Matcher(lambda texts: np.zeros((len(texts), 1)), 1, 1)
        self._matcher.set_commands([*library.ready(own), *library.others(own)])

    def choices(self) -> list[Item]:
        """Everything that can be a step."""
        return [item for item in self._library.items if not self._why_not(item)]

    def problem(self, step: str) -> str:
        """Why this cannot be a step, or ""."""
        if waiting_time(step) is not None:
            return ""
        found = self._find(step)
        has_text = found and isinstance(found.value, str)
        if not found or found.score < (_EXACT_BEFORE_TEXT if has_text else _EXACT):
            is_close = found and found.score >= _WORTH_A_HINT
            hint = f" Did you mean “{found.phrase}”?" if is_close else ""
            return f"I don't know “{step}”.{hint}"
        command = found.command
        if found.value is None and (slot := slot_for(command.action, command.target)):
            return f"“{step}” is not complete. {self._library.ask_for(command, slot)}"
        item = self._library.find(command.action, command.target)
        reason = self._why_not(item) if item else ""
        return f"“{step}” can't be a step. {reason}" if reason else ""

    def is_taken(self, name: str) -> bool:
        """Whether something else is called like this already."""
        found = self._find(name)
        is_exact = found is not None and found.score == _EXACT
        return is_exact and not found.command.target.startswith(f"{ROUTINES} ")

    def _find(self, text: str) -> Candidate | None:
        return next(iter(self._matcher.rank(text)), None)

    def _why_not(self, item: Item) -> str:
        if item.group == MY_ROUTINES:
            return _NO_NESTING
        if item.asks_first:
            return "I always ask before I do that."
        if item.is_app and not self._library.is_on(item):
            return "Allow the app on the Apps page first."
        return ""
