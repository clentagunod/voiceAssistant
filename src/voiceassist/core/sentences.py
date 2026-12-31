"""Phrases with free text in them, such as "search google for {text}".

The fixed words must be at the start (and the end) of the sentence. Everything else is the text,
exactly as it was written down.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from rapidfuzz.fuzz import ratio

from voiceassist.core.commands import Command
from voiceassist.core.numbers import TEXT
from voiceassist.core.text import (
    QUESTION_WORDS,
    SMALL_NUMBERS,
    politeness,
    sound_key,
    wants_something_else,
    words,
)

# Below the score of a phrase that fits completely. So "type my password" stays what it is,
# although it also begins like "type {text}".
_BEST_SCORE = 0.9
_GOOD_ENOUGH = 0.8
_ALIKE_LETTERS = 0.7  # "paint this" sounds like "point to", but does not look like it.
_SMALL_WORD = 3  # letters
_ENDINGS = " ,.;:!?…"
_SHORTENED = re.compile(r"\b(what|where|who|how|when)s\b")
_JOINED = re.compile(r"\b([a-z])(\d+)(?= points?\b)", re.IGNORECASE)  # "give team B5 points"


@dataclass(frozen=True)
class FoundText:
    score: float
    phrase: str
    command: Command
    text: str


@dataclass(frozen=True)
class _Phrase:
    original: str
    before: list[str]
    after: list[str]
    command: Command


class Sentences:
    def __init__(self, commands: Iterable[Command]) -> None:
        self._phrases = [
            _Phrase(phrase, *(_fixed(part) for part in phrase.split(TEXT, 1)), command)
            for command in commands
            for phrase in command.phrases
            if TEXT in phrase
        ]

    def find(self, sentence: str) -> FoundText | None:
        """The phrase that fits best. Of two that fit equally well, the longer one.

        But first one that begins with its own words: "type everybody is absent" is for "type
        {text}", not for "{text} is absent".
        """
        spoken = _JOINED.sub(r"\1 \2", sentence).split()
        plain = ["".join(_fixed(word)) for word in spoken]
        start = politeness(plain)
        found = [f for p in self._phrases if (f := _fit(p, spoken[start:], plain[start:]))]
        best = max(
            found,
            key=lambda f: (f.score, not f.phrase.startswith(TEXT), len(f.phrase)),
            default=None,
        )
        return best and replace(best, score=min(_BEST_SCORE, best.score))


def _fixed(text: str) -> list[str]:
    """The words, with "three" as "3", because speech recognition may write either."""
    return [str(SMALL_NUMBERS.get(word, word)) for word in words(text)]


def _fit(phrase: _Phrase, spoken: list[str], plain: list[str]) -> FoundText | None:
    opening, first = closing, last = 1.0, 0  # as good as it gets, for a side without fixed words
    if phrase.before:
        opening, first = _best_cut(phrase.before, plain)
    if phrase.after:
        closing, last = _best_cut(phrase.after, plain[first:], at_end=True)
    score = min(opening, closing)
    text = " ".join(spoken[first : len(spoken) - last]).strip(_ENDINGS)
    if score < _GOOD_ENOUGH or not words(text):
        return None
    return FoundText(score, phrase.original, phrase.command, text)


def _best_cut(fixed: list[str], plain: list[str], at_end: bool = False) -> tuple[float, int]:
    """How well the sentence starts or ends with these words, and how many of its words they are."""
    wanted = " ".join(fixed)
    best = 0.0, 0
    # Speech recognition may write one word more or less: "e mail", "youtube".
    for size in [len(fixed), len(fixed) - 1, len(fixed) + 1] if len(fixed) > 1 else [1]:
        if size <= len(plain):
            heard = " ".join(plain[-size:] if at_end else plain[:size])
            fits = _same(wanted, heard, may_only_sound_alike=size == len(fixed))
            best = max(best, (fits, size), key=lambda cut: cut[0])
    return best


def _same(wanted: str, heard: str, may_only_sound_alike: bool) -> float:
    wanted, heard = (_SHORTENED.sub(r"\1 is", text) for text in (wanted, heard))
    if wanted == heard:
        return 1.0
    if " " not in wanted or not words(heard):
        return 0.0  # "note" is not "not": one word must be exact, as what follows is free
    if re.findall(r"\d+", wanted) != re.findall(r"\d+", heard):
        return 0.0  # Six points are not five.
    if _has_other_small_word(wanted.split(), heard.split()):
        return 0.0
    if _asks_something_else(wanted, heard):
        return 0.0
    letters = ratio(wanted, heard) / 100
    if letters < _ALIKE_LETTERS or not may_only_sound_alike:
        return letters
    return max(letters, 0.95 * ratio(sound_key(wanted), sound_key(heard)) / 100)


def _asks_something_else(wanted: str, heard: str) -> bool:
    """ "Why is" sounds like "where is", and "print the" like "point to". "There is" is no question
    at all."""
    first, other = (text.split()[0] for text in (wanted, heard))
    if first == "play" and other != "play":
        return True  # "Display the album" and "don't play the album" must never start playback.
    asked = {first, other} & QUESTION_WORDS
    is_other_question = len(asked) == 1 and sound_key(first) != sound_key(other)
    return len(asked) == 2 or is_other_question or wants_something_else(heard, wanted, True)


def _has_other_small_word(wanted: list[str], heard: list[str]) -> bool:
    """ "Point it" and "point at" are not "point to". Of two words, a small one says a lot."""
    return len(wanted) == len(heard) == 2 and any(
        len(word) <= _SMALL_WORD and sound_key(word) != sound_key(other)
        for word, other in zip(wanted, heard, strict=True)
    )
