"""Reads aloud what is selected, or the page, the slide or the document in the window in use.

It works on its own thread, so that the assistant can listen meanwhile. Over its own voice it cannot
hear anybody: in a test it missed "stop" 9 times out of 10. In a pause, it heard every single one.
So it reads in short parts and leaves a pause after each sentence, like a polite person.
"""

import json
import logging
import math
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from voiceassist.actions.abilities import Abilities
from voiceassist.actions.desktop import Desktop, Window
from voiceassist.actions.errors import ActionError
from voiceassist.actions.modes import Mode
from voiceassist.core.text import words
from voiceassist.system import SYSTEM_PYTHON, run_tool

log = logging.getLogger(__name__)

_HELPERS = Path(__file__).parents[1] / "helpers"
_LOOKING_SECONDS = 8
_NO_TEXT = "I don't see any text there. Select it with the mouse, then say “read this”."
_NO_PAGES = (
    "Select the text with the mouse, then say “read this”. To read whole pages, I need “Click by "
    "voice” in Settings."
)
_STOP = {"stop", "enough", "quiet", "silence", "pause"}
_PAUSE, _BREATH = 0.9, 0.2  # seconds after a sentence, and inside a long one
_LONGEST_WAIT = 6.0  # for somebody who speaks in a pause
_LONG = 110  # letters, about 7 seconds
_RECENT = 3  # parts that may still be in what the microphone hears
_MOST_LETTERS = 30_000  # about half an hour
_ENDS = (".", "!", "?", "…", ":")

_REFERENCE = re.compile(r"\[(?:\d+|[a-z]|note \d+|edit|citation needed)\]", re.IGNORECASE)
_ADDRESS = re.compile(r"(?:https?://|www\.)\S*[\w/]")
_NOT_SPOKEN = re.compile(r"[\x00-\x08\x0b-\x1f\u00ad\u200b-\u200f\ufffc•▪●*_#|]")
_SENTENCE_ENDS = re.compile(
    r"(?<=[.!?…])(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bSt\.)(?<!\bMrs\.)(?<!\b[A-Z]\.)"
    r"[\"'”’)]*\s+(?=[\"'“‘(]*[A-Z0-9])"
)
_WRAPPED = 0.7  # A line that is this full compared to the longest one goes on in the next one.


class TextFinder:
    """Finds what to read. `office_text` asks LibreOffice, which knows its own documents best."""

    def __init__(
        self, desktop: Desktop, office_text: Callable[[], str], may_look: Callable[[], bool]
    ) -> None:
        self._desktop = desktop
        self._office_text = office_text
        self._may_look = may_look  # through the accessibility service

    def selected(self) -> str:
        """What is selected in the window in use, or "" if nothing is."""
        if not self._desktop.has_selection(self._desktop.current()):
            return ""
        script = str(_HELPERS / "selection.py")
        return (run_tool(SYSTEM_PYTHON, "-I", script, seconds=_LOOKING_SECONDS) or "").strip()

    def page(self) -> str:
        window = self._desktop.current()
        if window.is_office:
            return self._office_text()
        if not self._may_look():
            raise ActionError(_NO_PAGES)
        return self._look_into(window)

    def _look_into(self, window: Window) -> str:
        script = str(_HELPERS / "accessibility.py")
        found = run_tool(
            *(SYSTEM_PYTHON, "-I", script, "text", str(window.process)), seconds=_LOOKING_SECONDS
        )
        return "\n".join(map(unwrap, json.loads(found or "[]")))


class Reader(Mode):
    explanation = "Reading aloud. Say “stop” in a pause, or click the circle."
    reads_aloud = True
    patience = math.inf

    def __init__(self, abilities: Abilities, sleep: Callable[[float], object] = time.sleep) -> None:
        self._abilities = abilities
        self._sleep = sleep
        self._waiting: deque[str] = deque()
        self._recent: deque[str] = deque(maxlen=_RECENT)
        self._is_told_to_stop = threading.Event()
        self._thread: threading.Thread | None = None

    def begin(self, text: str) -> "Reader":
        self._waiting = deque(parts_of(text[:_MOST_LETTERS]))
        if not self._waiting:
            raise ActionError(_NO_TEXT)
        self.being_read = text
        return self.go_on()

    def go_on(self) -> "Reader":
        """From where it was stopped."""
        if not self._waiting:
            raise ActionError("There is nothing left to read. Say “read this” first.")
        self._abilities.speak("")  # This fails if it has no voice, or its speaker is away.
        self._is_told_to_stop.clear()
        self._thread = threading.Thread(target=self._read, name="reading", daemon=True)
        self._thread.start()
        return self

    @property
    def is_over(self) -> bool:
        return self._thread is None or not self._thread.is_alive()

    def take(self, text: str) -> str:
        """Stop if somebody said so, and not the text that it is reading itself."""
        if _STOP.isdisjoint(set(words(text)) - set(words(" ".join(self._recent)))):
            return ""
        self.end()
        return "I stopped reading. “Keep reading” goes on."

    def end(self) -> str:
        self._is_told_to_stop.set()
        while self._thread and self._thread.is_alive():
            self._abilities.hush()
            self._thread.join(0.05)
        return ""

    def _read(self) -> None:
        try:
            while self._waiting and not self._is_told_to_stop.is_set():
                part = self._waiting[0]
                self._recent.append(part)
                self._abilities.speak(part)
                if self._is_told_to_stop.is_set():
                    return  # It was cut off, so it comes again after "keep reading".
                self._waiting.popleft()
                self._rest(part)
        except ActionError as error:  # Such as a headset that was turned off.
            self._abilities.notify(str(error))
        except Exception:  # The mode ends with this thread.
            log.exception("Could not read aloud")

    def _rest(self, part: str) -> None:
        if not part.endswith(_ENDS):
            self._sleep(_BREATH)
            return
        self._sleep(_PAUSE)
        waited = 0.0
        while self._abilities.hears_someone() and waited < _LONGEST_WAIT:
            if self._is_told_to_stop.is_set():
                return
            self._sleep(_BREATH)
            waited += _BREATH


def parts_of(text: str) -> list[str]:
    """What can be read aloud, in parts of a few seconds each. Every line is on its own."""
    text = _NOT_SPOKEN.sub(" ", _ADDRESS.sub("a link", _REFERENCE.sub("", text)))
    parts = []
    for line in text.splitlines():
        sentences = [part.strip() for part in _SENTENCE_ENDS.split(" ".join(line.split()))]
        for sentence in filter(words, sentences):
            *starts, end = _shorten(sentence)
            parts += [*starts, end if end.endswith(_ENDS) else f"{end}."]
    return parts


def unwrap(text: str) -> str:
    """Put lines together again that were only broken because the page is not wider."""
    lines = [line.strip() for line in text.splitlines()]
    longest = max(map(len, lines), default=0)
    whole = ""
    for line in lines:
        goes_on = len(line) >= _WRAPPED * longest and not line.endswith(_ENDS)
        whole += line + (" " if goes_on else "\n")
    return whole.strip()


def _shorten(sentence: str) -> list[str]:
    """Break a long sentence where a person would breathe."""
    if len(sentence) <= _LONG:
        return [sentence]
    for sign in (r"[,;:–—]\s", r"\s"):
        places = [found.end() for found in re.finditer(sign, sentence[:_LONG])]
        if places and places[-1] > _LONG // 4:
            break
    cut = places[-1] if places else _LONG
    return [sentence[:cut].strip(), *_shorten(sentence[cut:].strip())]
