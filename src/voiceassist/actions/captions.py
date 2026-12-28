"""Live captions: everyone in the room can read what the teacher says. None of it is saved.

Like lesson notes, they only show saved voices, so that no student's words appear on the screen.
"""

import time
from collections.abc import Callable

from voiceassist.actions.display import Caption, Show
from voiceassist.actions.errors import ActionError
from voiceassist.core.numbers import Value

_ONLY_SAVED_VOICES = (
    "I only show the words of saved voices, not those of students. Turn on Voice Recognition in "
    "Settings first."
)
_FORGOTTEN_SECONDS = 15 * 60


class Captions:
    def __init__(
        self,
        show: Show,
        knows_voices: Callable[[], bool],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._show = show
        self._knows_voices = knows_voices
        self._clock = clock
        self._last = 0.0
        self.is_on = False

    @property
    def explanation(self) -> str:
        """For the window, like that of a mode."""
        return "Showing your words. “Stop the captions” ends it." if self.is_on else ""

    @property
    def is_forgotten(self) -> bool:
        """Whether nobody spoke for a long time, so that the next words may be private."""
        return self.is_on and self._clock() - self._last > _FORGOTTEN_SECONDS

    def do(self, what: str, _said: Value | None = None) -> str:
        if what == "off":
            self.end()
            return ""
        if not self._knows_voices():
            raise ActionError(_ONLY_SAVED_VOICES)
        self.is_on, self._last = True, self._clock()
        return "I'm showing what you say."

    def write(self, text: str, is_finished: bool = True) -> None:
        """An unfinished sentence is replaced by the next text, also by an empty one."""
        if self.is_on:
            self._last = self._clock()
            self._show(Caption(text, is_finished))

    def end(self) -> None:
        if self.is_on:
            self.is_on = False
            self._show(Caption(is_over=True))
