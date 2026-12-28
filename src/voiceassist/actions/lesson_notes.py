"""Lesson notes: writes down what the teacher says, while commands keep working.

Only saved voices are written down, so that no student is recorded without knowing. The document
stays on this computer. It is complete after every sentence, so nothing is lost if the power goes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from voiceassist.actions.document import (
    HEADING,
    TEXT,
    TITLE,
    new_file,
    newest_file,
    write_document,
)
from voiceassist.actions.errand import Errand
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import desktop_open
from voiceassist.actions.machine import known_folder
from voiceassist.actions.modes import Mode
from voiceassist.core.dates import say_time

_FOLDER = "Lesson notes"  # in the Documents folder
_ONLY_SAVED_VOICES = (
    "I only write down saved voices, so that no student is recorded. Turn on Voice Recognition in "
    "Settings first."
)
_NEW_PARAGRAPH = timedelta(seconds=60)
_LONG_PARAGRAPH = 700  # letters
_WORTH_A_SUMMARY = 60  # words
_LONGEST_PART = 24_000  # letters that the AI model reads at once, about half an hour of talking
_SUMMARY_TOKENS = 260
_TASK = (
    "A teacher's lesson was written down by speech recognition, so some words may be wrong. Write "
    "a summary of three to six short sentences for students who were absent, each on a line of its "
    "own. First say what the lesson was about, then what was explained, and at the end the "
    "homework, tests and dates. Only use what the teacher said. Do not greet anybody."
)


@dataclass
class _Paragraph:
    began: datetime
    ended: datetime
    sentences: list[str]

    @property
    def text(self) -> str:
        return " ".join(self.sentences)


class LessonNotes(Mode):
    """One lesson after the other. The last one stays in memory until its summary is written."""

    explanation = "Taking notes. Commands still work, and “stop taking notes” ends it."
    patience = 15 * 60.0

    def __init__(
        self,
        think: Callable[[str, str, int], str],
        knows_voices: Callable[[], bool],
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._think = think
        self._knows_voices = knows_voices
        self._clock = clock
        self._paragraphs: list[_Paragraph] = []
        self._path: Path | None = None
        self._summary: list[str] = []
        self.errand = Errand()

    def begin(self) -> "LessonNotes":
        if not self._knows_voices():
            raise ActionError(_ONLY_SAVED_VOICES)
        if self.errand.is_busy:
            raise ActionError("I'm still writing the summary of the last lesson.")
        self._paragraphs, self._summary, self._path = [], [], None
        return self

    def take(self, text: str) -> str:
        now = self._clock()
        last = self._paragraphs[-1] if self._paragraphs else None
        if last and now - last.ended < _NEW_PARAGRAPH and len(last.text) < _LONG_PARAGRAPH:
            last.sentences.append(text)
            last.ended = now
        else:
            self._paragraphs.append(_Paragraph(now, now, [text]))
        self._save()
        return ""

    def do(self, what: str) -> str:
        if what not in ("undo", "say"):
            return super().do(what)
        if not self._paragraphs:
            raise ActionError("There are no notes yet.")
        last = self._paragraphs[-1]
        if what == "say":
            return last.sentences[-1]
        last.sentences.pop()
        if not last.sentences:
            self._paragraphs.pop()
        self._save()
        return ""

    def end(self) -> str:
        count = self._count()
        if not count:
            if self._path:  # Everything was taken back.
                self._path.unlink(missing_ok=True)
            return "You didn't say anything, so there are no notes."
        if count >= _WORTH_A_SUMMARY:
            self.errand.start(self._sum_up)
        return f"I wrote down {count:,} words. Say “open my lesson notes” to see them."

    def open_last(self) -> str:
        newest = newest_file(_folder())
        if newest is None:
            raise ActionError("There are no lesson notes yet. Say “take notes” in a lesson.")
        desktop_open(str(newest))
        return ""

    def _sum_up(self) -> str:
        """Works in the background, because a long lesson takes a minute without a graphics card."""
        said = " ".join(paragraph.text for paragraph in self._paragraphs)
        lines = []
        for start in range(0, len(said), _LONGEST_PART):
            part = said[start : start + _LONGEST_PART]
            lines += self._think(_TASK, part, _SUMMARY_TOKENS).splitlines()
        if not lines:
            return "Your lesson notes have no summary, because the AI model isn't on."
        self._summary = lines
        self._save()
        return "The summary of your lesson is ready."

    def _count(self) -> int:
        return sum(len(paragraph.text.split()) for paragraph in self._paragraphs)

    def _save(self) -> None:
        if not self._paragraphs:
            return
        began, ended = self._paragraphs[0].began, self._paragraphs[-1].ended
        parts = [
            (TITLE, f"Lesson of {began:%A, %B %-d, %Y}"),
            (TEXT, f"{say_time(began)} to {say_time(ended)}, {self._count():,} words"),
        ]
        if self._summary:
            parts.append((HEADING, "Summary by the AI model, which can be wrong"))
            parts += [(TEXT, line) for line in self._summary]
            parts.append((HEADING, "What was said"))
        parts += [(TEXT, f"{say_time(p.began)}  {p.text}") for p in self._paragraphs]
        try:
            if self._path is None:
                self._path = new_file(_folder(), f"Lesson {began:%Y-%m-%d %H-%M}")
            write_document(self._path, parts)
        except OSError:
            raise ActionError("I couldn't save the lesson notes. Is the disk full?") from None


def _folder() -> Path:
    folder = known_folder("DOCUMENTS") / _FOLDER
    folder.mkdir(exist_ok=True)
    return folder
