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
    words,
)

# Below the score of a phrase that fits completely. So "type my password" stays what it is,
# although it also begins like "type {text}".
_BEST_SCORE = 0.9
_GOOD_ENOUGH = 0.8
_ALIKE_LETTERS = 0.7  # "paint this" sounds like "point to", but does not look like it.
_ENDINGS = " ,.;:!?…"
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
        """The phrase that fits best. Of two that fit equally well, the longer one."""
        spoken = _JOINED.sub(r"\1 \2", sentence).split()
        plain = ["".join(_fixed(word)) for word in spoken]
        start = politeness(plain)
        found = [f for p in self._phrases if (f := _fit(p, spoken[start:], plain[start:]))]
        best = max(found, key=lambda f: (f.score, len(f.phrase)), default=None)
        return best and replace(best, score=min(_BEST_SCORE, best.score))


def _fixed(text: str) -> list[str]:
    """The words, with "three" as "3", because speech recognition may write either."""
    return [str(SMALL_NUMBERS.get(word, word)) for word in words(text)]


def _fit(phrase: _Phrase, spoken: list[str], plain: list[str]) -> FoundText | None:
    opening, first = _best_cut(phrase.before, plain)
    closing, last = 1.0, 0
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
    if wanted == heard:
        return 1.0
    if " " not in wanted:
        return 0.0  # "note" is not "not": one word must be exact, as what follows is free
    if re.findall(r"\d+", wanted) != re.findall(r"\d+", heard):
        return 0.0  # Six points are not five.
    asked = {text.split()[0] for text in (wanted, heard)}
    if len(asked) == 2 and asked <= QUESTION_WORDS:
        return 0.0  # "Why is" sounds like "where is", but asks for something else.
    letters = ratio(wanted, heard) / 100
    if letters < _ALIKE_LETTERS or not may_only_sound_alike:
        return letters
    return max(letters, 0.95 * ratio(sound_key(wanted), sound_key(heard)) / 100)
