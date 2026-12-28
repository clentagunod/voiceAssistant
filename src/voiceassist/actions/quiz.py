"""Writes a quiz about the slides, with the AI model on this computer.

The model makes mistakes. So each question goes back to it without the answer, and stays only if the
model finds that answer again. This catches many wrong ones, but not all of them. The teacher has to
check the rest, and the answer key says so.
"""

import random
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from math import ceil
from pathlib import Path
from textwrap import shorten
from typing import Any, Protocol

from rapidfuzz.fuzz import ratio

from voiceassist.actions.abilities import Abilities
from voiceassist.actions.answers import for_level
from voiceassist.actions.document import (
    CHOICES,
    NEW_PAGE,
    QUESTION,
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
from voiceassist.actions.slides import SlideText
from voiceassist.core.language import STILL_LOADING
from voiceassist.core.numbers import Value
from voiceassist.core.text import normalize

_FOLDER = "Quizzes"  # in the Documents folder
_USUAL, _MOST = 5, 30  # questions
_AT_ONCE, _MORE = 5, 2  # It writes some more than are needed, because not all of them are good.
_PART = 250  # letters. Slides with less text have too few facts for several questions.
_TOO_LITTLE = 40  # letters, even for one question
_TOKENS = 90  # for a question with its answers
_LETTERS = "ABCD"
_LONGEST, _LONGEST_TITLE = 220, 80  # letters
_SAME, _ALMOST_SAME = 80, 50  # how alike two questions are, in percent

_TASK = (
    "Write {count} multiple-choice questions for a school quiz about the text of these slides. "
    "Every question has one right answer and three wrong answers. Only ask about facts that are in "
    "the text, never about the slides themselves.{level} Write each one exactly like this:\n"
    "Question: ...?\nRight: ...\nWrong: ...\nWrong: ...\nWrong: ..."
)
_FORM = (
    'root ::= question{{{count}}}\nquestion ::= "Question: " [^?\\n]+ "?\\nRight: " answer '
    '"Wrong: " answer "Wrong: " answer "Wrong: " answer\nanswer ::= [^\\n]+ "\\n"'
)
_WRITTEN = re.compile(r"Question: (.+)\nRight: (.+)\nWrong: (.+)\nWrong: (.+)\nWrong: (.+)")
_CHECK = (
    "Read the text of these slides. Then answer the question with the letter of the best answer. "
    "Write only that letter."
)
_WARNING = (
    "The AI model wrote this quiz, and it makes mistakes. Check every question and every answer "
    "before you use it."
)
_NO_MODEL = "I need the AI model for that. Turn on “Understand my own words” in Settings first."
_ONLY_ENGLISH = "I can only write good questions about slides in English."

# Every text in Filipino is full of these, and none of them is an English word.
_FILIPINO = {"ang", "ng", "mga", "sa", "ay", "ito", "na", "ni", "nang", "isang", "kung", "hindi"}
_FEW = 0.12  # of all words: some names in an English text, but not a text in Filipino

# The titles of slides about the work in class, and lines that say where to find it.
_NOT_THE_TOPIC = re.compile(
    r"(?:(?:my|our|your|the|group|learning|mga) )*(?:homework|assignments?|seat ?works?|exercises?"
    r"|activit(?:y|ies)|quiz(?:zes)?|objectives?|references?|sources|thank you|try (?:it|this)"
    r"|takdang[ -]aralin|gawain|pagsasanay|layunin|sanggunian|salamat)[\W\d]*",
    re.IGNORECASE,
)
_PAGE = re.compile(r"\b(?:pages?|pp?\.|pahina) ?\d", re.IGNORECASE)

_TEXT_ITSELF = r"\b(?:the|this|these) (?:text|slides?|passage|presentation)\b"
_AS_THE_TEXT_SAYS = re.compile(
    rf",?\s*\b(?:according to|(?:(?:as )?(?:\w+ed|shown) )?(?:in|on|by)) {_TEXT_ITSELF},?",
    re.IGNORECASE,
)
# The model is bad at these: what is not true, what the text is for, and "all of the above". And
# "Which types are mentioned in the text?" makes no sense without the text.
_BAD_QUESTION = re.compile(
    rf"\b(?:not|except|false|incorrect|untrue)\b|n['’]t\b|{_TEXT_ITSELF}"
    r"|\b(?:is|are|was|were)\?$",
    re.IGNORECASE,
)
_BAD_CHOICE = re.compile(r"\b(?:all|none|both|any) of (?:the|these)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Question:
    text: str
    choices: tuple[str, ...]  # as they are printed
    right: int  # which of them

    @property
    def letter(self) -> str:
        return _LETTERS[self.right]


@dataclass
class Part:
    """Slides that follow each other, and what is asked about them."""

    slides: list[tuple[int, str]]  # their numbers and texts
    questions: list[Question] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(text for _, text in self.slides)

    @property
    def letters(self) -> int:
        return sum(len(text) for _, text in self.slides)

    @property
    def place(self) -> str:
        first, last = self.slides[0][0], self.slides[-1][0]
        return f"slide {first}" if first == last else f"slides {first} to {last}"


class Office(Protocol):
    def presentation(self) -> list[tuple[int, SlideText]]: ...


class Quizzes:
    def __init__(
        self,
        office: Office,
        abilities: Abilities,
        get: Callable[[str], Any],
        dice: random.Random | None = None,
    ) -> None:
        """`get` looks up a setting. The `dice` decide where the right answer stands."""
        self._office = office
        self._abilities = abilities
        self._get = get
        self._dice = dice or random.Random()  # noqa: S311 - nothing secret
        self.errand = Errand()

    def do(self, what: str, count: Value | None) -> str:
        if what == "open":
            return self._open()
        return self._make(_USUAL if count is None else int(count))

    def _open(self) -> str:
        quiz = newest_file(_folder())
        if quiz is None:
            raise ActionError("There is no quiz yet. Open your slides and say “make a quiz”.")
        desktop_open(str(quiz))
        return ""

    def _make(self, count: int) -> str:
        if self.errand.is_busy:
            raise ActionError("I'm still writing the last quiz.")
        if not 1 <= count <= _MOST:
            raise ActionError(f"I can write 1 to {_MOST} questions.")
        if self._abilities.will_think():
            raise ActionError(STILL_LOADING)
        if not self._abilities.can_think():
            raise ActionError(_NO_MODEL)
        shown = self._office.presentation()
        slides = [(number, text) for number, slide in shown if (text := _topic(slide))]
        if Part(slides).letters < _TOO_LITTLE:
            raise ActionError("There is too little text on your slides for a quiz.")
        said = " ".join(text for _, text in slides).lower().split()
        if sum(word in _FILIPINO for word in said) > _FEW * len(said):
            raise ActionError(_ONLY_ENGLISH)
        title = next((slide.title for _, slide in shown if slide.title.strip()), "")
        self.errand.start(lambda: self._write(title, slides, count))
        return f"I'm writing a quiz with {_questions(count)}. I'll tell you when it's ready."

    def _write(self, title: str, slides: list[tuple[int, str]], count: int) -> str:
        """Works in the background. It takes some seconds, or minutes without a graphics card."""
        parts = parts_of(slides, count)
        for index, part in enumerate(parts):
            missing = count - len(_all(parts))
            self._ask_about(part, ceil(missing / (len(parts) - index)), parts)
        for slide in slides:  # On its own, each one leads to other questions.
            if len(_all(parts)) < count and len(slide[1]) >= _TOO_LITTLE:
                parts.append(Part([slide]))
                self._ask_about(parts[-1], 1, parts)
        parts.sort(key=lambda part: part.slides[0])
        made = len(_all(parts))
        if not made:
            raise ActionError("I couldn't write good questions about these slides.")
        _save(title, parts)
        start = f"Your quiz with {_questions(made)} is ready."
        if made < count:
            start = f"Your quiz is ready, but I found only {_questions(made)} that made sense."
        return f"{start} Check it before you use it. “Open the quiz” shows it."

    def _ask_about(self, part: Part, count: int, parts: list[Part]) -> None:
        """Add at most so many questions about this part, and none that is there already."""
        if count <= 0:
            return
        wanted = min(count + _MORE, _AT_ONCE)
        task = _TASK.format(count=wanted, level=for_level(self._get))
        form = _FORM.format(count=wanted)
        written = self._abilities.think(task, part.text, wanted * _TOKENS, form)
        for question in read_questions(written, self._dice):
            is_new = not any(_is_same(question, other) for other in _all(parts))
            if len(part.questions) < count and is_new and self._is_right(question, part.text):
                part.questions.append(question)

    def _is_right(self, question: Question, text: str) -> bool:
        asked = f"{text}\n\nQuestion: {question.text}\n{_listed(question)}"
        return self._abilities.think(_CHECK, asked, 1, "root ::= [A-D]") == question.letter


def parts_of(slides: Sequence[tuple[int, str]], count: int) -> list[Part]:
    """Divide them into parts with about the same amount of text, at most one for each question."""
    size = max(_PART, Part(list(slides)).letters / count)
    parts = [Part([])]
    for slide in slides:
        if parts[-1].letters >= size:
            parts.append(Part([]))
        parts[-1].slides.append(slide)
    if len(parts) > 1 and parts[-1].letters < _PART / 2:
        rest = parts.pop()
        parts[-1].slides += rest.slides
    return parts


def read_questions(written: str, dice: random.Random) -> list[Question]:
    """Those of the model's questions that can be used."""
    found = (_question(*match.groups(), dice=dice) for match in _WRITTEN.finditer(written))
    return [question for question in found if question]


def _question(text: str, *choices: str, dice: random.Random) -> Question | None:
    text = _AS_THE_TEXT_SAYS.sub("", text).strip()
    text = text[:1].upper() + text[1:]
    right, *wrong = plain = [choice.strip(" .").casefold() for choice in choices]
    has_two_right_ones = any(f" {right} " in f" {choice} " for choice in wrong)
    if len(set(plain)) < len(plain) or "" in plain or has_two_right_ones:
        return None
    is_too_long = max(map(len, (text, *choices))) > _LONGEST
    if is_too_long or _BAD_QUESTION.search(text) or any(map(_BAD_CHOICE.search, choices)):
        return None
    order = dice.sample(range(len(choices)), len(choices))
    return Question(text, tuple(choices[i] for i in order), order.index(0))


def _is_same(one: Question, other: Question) -> bool:
    alike = ratio(normalize(one.text), normalize(other.text))
    has_same_answer = one.choices[one.right] == other.choices[other.right]
    return alike >= (_ALMOST_SAME if has_same_answer else _SAME)


def _topic(slide: SlideText) -> str:
    """What it says about the topic, or "" if it is about the work in class."""
    lines = [line.strip() for line in slide.text.splitlines() if line.strip()]
    if _NOT_THE_TOPIC.fullmatch(slide.title.strip() or "".join(lines[:1])):
        return ""
    return "\n".join(line for line in lines if not _PAGE.search(line))


def _all(parts: Iterable[Part]) -> list[Question]:
    return [question for part in parts for question in part.questions]


def _listed(question: Question) -> str:
    lines = zip(_LETTERS, question.choices, strict=True)
    return "\n".join(f"{letter}. {choice}" for letter, choice in lines)


def _questions(count: int) -> str:
    return "1 question" if count == 1 else f"{count} questions"


def _folder() -> Path:
    folder = known_folder("DOCUMENTS") / _FOLDER
    folder.mkdir(exist_ok=True)
    return folder


def _save(title: str, parts: Iterable[Part]) -> None:
    title = shorten(title, _LONGEST_TITLE, placeholder="…")
    asked = [(question, part.place) for part in parts for question in part.questions]
    sheet = [
        (TITLE, f"Quiz: {title}" if title else "Quiz"),
        (
            TEXT,
            f"Name: {'_' * 28}  Class: {'_' * 12}  Date: {'_' * 12}  Score: ____ / {len(asked)}",
        ),
    ]
    key = [(NEW_PAGE, "Answer key"), (TEXT, _WARNING)]
    for number, (question, place) in enumerate(asked, start=1):
        sheet += [(QUESTION, f"{number}. {question.text}"), (CHOICES, _listed(question))]
        answer = question.choices[question.right]
        key.append((TEXT, f"{number}. {question.letter}: {answer} ({place})"))
    try:
        path = new_file(_folder(), f"Quiz {datetime.now():%Y-%m-%d %H-%M}")
        write_document(path, sheet + key)
    except OSError:
        raise ActionError("I couldn't save the quiz. Is the disk full?") from None
