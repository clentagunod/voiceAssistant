"""Finds a slide by what is written on it, and tells what is on the next one.

It compares words, so it cannot find a picture without any text.
"""

from dataclasses import dataclass
from typing import Protocol

from rapidfuzz.fuzz import ratio

from voiceassist.actions.errors import ActionError
from voiceassist.core.numbers import Value
from voiceassist.core.text import key_words, normalize, sound_key

_TITLE, _TEXT, _NOTES = 1.0, 0.8, 0.6  # A title says best what a slide is about.
_ENOUGH = 0.6  # of the words that were said
_WHOLE_WORD = 4  # letters; shorter ones must be exact, such as "ph" and "DNA"
_LONG_WORD = 6  # letters, in which speech recognition may have made a mistake
_LIKE_LETTERS, _LIKE_SOUND = 80, 88
_SAID_AT_ONCE = 300  # letters of the next slide
_NOT_FOUND = "I found no slide about that. I can only find what is written on them."


@dataclass(frozen=True)
class SlideText:
    title: str = ""
    text: str = ""  # everything on it, also the title
    notes: str = ""


class Show(Protocol):
    """What it needs from the slideshow."""

    def slides(self) -> tuple[int, list[SlideText]]: ...
    def slide(self, is_next: bool) -> SlideText | None: ...
    def go_to(self, number: int) -> None: ...


class Slides:
    def __init__(self, show: Show) -> None:
        self._show = show

    def do(self, what: str, said: Value | None) -> str:
        return self._tell_next() if what == "next" else self._find(str(said))

    def notes(self) -> str:
        """What the teacher wrote for themselves about the slide that is shown."""
        slide = self._show.slide(False)
        if slide is None or not slide.notes.strip():
            raise ActionError("This slide has no notes.")
        return slide.notes

    def _find(self, said: str) -> str:
        current, slides = self._show.slides()
        fitting = best_slides(said, slides)
        if not fitting:
            raise ActionError(_NOT_FOUND)
        # Said again, it goes on to the next one that fits as well.
        index = next((i for i in fitting if i > current), fitting[0])
        if index == current:
            return "This is the only slide about that."
        self._show.go_to(index + 1)
        others = len(fitting) - 1
        more = f" {others} more {'slide fits' if others == 1 else 'slides fit'}." if others else ""
        return f"Slide {index + 1}.{more}"

    def _tell_next(self) -> str:
        slide = self._show.slide(True)
        if slide is None:
            raise ActionError("This is the last slide.")
        lines = [line.strip() for line in slide.text.splitlines() if line.strip()]
        if not lines:
            raise ActionError("There is no text on the next slide.")
        said = ""
        for line in lines:
            if said and len(said) + len(line) > _SAID_AT_ONCE:
                break
            said += line if line.endswith((".", "!", "?", ":")) else f"{line}."
            said += " "
        return said.strip()


def best_slides(said: str, slides: list[SlideText]) -> list[int]:
    """Those that fit best, in their order. More than one if there is no difference."""
    wanted = key_words(normalize(said))
    fits = [_fit(wanted, slide) for slide in slides]
    best = max(fits, default=0)
    return [i for i, fit in enumerate(fits) if best and fit == best]


def _fit(wanted: list[str], slide: SlideText) -> float:
    """How well a slide fits, from 0 to 1. Words in its title count most."""
    best, there = 0.0, []
    for worth, text in ((_TITLE, slide.title), (_TEXT, slide.text), (_NOTES, slide.notes)):
        there += normalize(text).split()
        share = sum(_occurs(word, there) for word in wanted) / len(wanted)
        if len("".join(wanted)) >= _LONG_WORD and "".join(wanted) in "".join(there):
            share = 1.0  # "photo synthesis"
        if share >= _ENOUGH:
            best = max(best, worth * share)
    return best


def _occurs(word: str, there: list[str]) -> bool:
    return any(_is_same(word, other) for other in there)


def _is_same(word: str, other: str) -> bool:
    if word == other:
        return True
    if min(len(word), len(other)) < _WHOLE_WORD:
        return False
    if word.startswith(other) or other.startswith(word):
        return True  # "plant" and "plants"
    if min(len(word), len(other)) < _LONG_WORD:
        return False
    letters = ratio(word, other)
    return letters >= _LIKE_LETTERS or (
        letters >= _LIKE_SOUND - 30 and ratio(sound_key(word), sound_key(other)) >= _LIKE_SOUND
    )
