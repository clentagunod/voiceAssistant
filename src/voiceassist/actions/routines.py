"""Routines: one sentence starts several steps. Each step is something that you could also say."""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from voiceassist.actions.errors import ActionError
from voiceassist.core.numbers import find_duration
from voiceassist.core.text import words
from voiceassist.storage.shelf import Shelf

ROUTINES = "routine"  # the shelf in the database
_LONGEST_WAIT = 60  # seconds


@dataclass(frozen=True)
class Routine:
    name: str  # what to say, such as "Start class"
    steps: list[str]


class Routines:
    def __init__(
        self,
        shelf: Shelf[Routine],
        carry_out: Callable[[str], str],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._shelf = shelf
        self._carry_out = carry_out
        self._sleep = sleep
        self._is_running = False

    def run(self, number: int) -> str:
        """Carry out the steps of this routine. Returns all replies."""
        routine = self._shelf.get(number)
        if routine is None:
            raise ActionError("That routine isn't there any more.")
        if self._is_running:
            raise ActionError("A routine can't start another routine.")
        self._is_running = True
        try:
            return take_all(routine.steps, self._take)
        finally:
            self._is_running = False

    def _take(self, step: str) -> str:
        if (seconds := waiting_time(step)) is None:
            return self._carry_out(step)
        self._sleep(seconds)
        return ""


def take_all(steps: Sequence[str], take: Callable[[str], str]) -> str:
    """One after the other, until one fails. Returns all replies."""
    replies = []
    for count, step in enumerate(steps, start=1):
        try:
            replies.append(take(step))
        except ActionError as error:
            raise ActionError(f"Step {count} didn't work. {error}") from None
    return " ".join(filter(None, replies)) or "Done."


def waiting_time(step: str) -> int | None:
    """The seconds in "wait 5 seconds", which is a step of its own. None for any other step."""
    if words(step)[:1] != ["wait"]:
        return None
    found = find_duration(step)
    return min(_LONGEST_WAIT, found.value) if found else 1
