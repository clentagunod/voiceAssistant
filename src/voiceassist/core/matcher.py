"""Compares what was heard with the known phrases and scores how similar they are.

Three views are combined, because each one fails differently:
  spelling - catches small transcription slips ("next slid")
  sound    - catches mispronunciation ("neck slide")
  meaning  - catches different wording ("return to the previous slide")
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum

import numpy as np
from rapidfuzz import process
from rapidfuzz.fuzz import ratio

from voiceassist.core.commands import Command
from voiceassist.core.numbers import EXAMPLES, TEXT, Value, fill_in, find_slot, slot_of
from voiceassist.core.sentences import Sentences
from voiceassist.core.text import (
    are_opposites,
    is_negated,
    key_words,
    normalize,
    sound_key,
    vowels,
    wants_something_else,
)

Embed = Callable[[Sequence[str]], np.ndarray]

# If two different commands score this close together, ask instead of guessing.
_CLOSE_CALL = 0.05
_SAME_SOUND_SCORE = 0.9
_DISTINCT_SOUND = 4  # letters; shorter sounds are shared by too many words
_ONE_WORD_LIMIT = 0.65  # enough to ask, not enough to run
_COMPARED_IN_DETAIL = 60  # phrases; the rest of a long list is only skimmed


class Decision(Enum):
    RUN = "run"
    ASK = "ask"
    IGNORE = "ignore"


@dataclass(frozen=True)
class Candidate:
    """A command, and how well the best of its phrases fits what was said."""

    score: float
    phrase: str
    command: Command
    value: Value | None = None  # the number, seconds or text that was said, if the phrase has one


@dataclass(frozen=True)
class Match:
    decision: Decision
    score: float = 0.0
    phrase: str = ""
    command: Command | None = None
    runner_up: str = ""
    runner_up_score: float = 0.0
    value: Value | None = None


@dataclass(frozen=True)
class _Phrase:
    original: str
    slot: str  # "{number}", "{duration}" or "". The ones with "{text}" are in Sentences.
    text: str
    sound: str
    command: Command


@dataclass(frozen=True)
class _Heard:
    """What was said, prepared for the phrases with one kind of slot."""

    text: str
    sound: str
    meanings: np.ndarray  # how close it is to each phrase
    value: int | None


def decide(candidates: Sequence[Candidate], run_score: float, ask_score: float) -> Match:
    """Whether the first of these candidates, sorted by score, is good enough to run or to ask."""
    if not candidates:
        return Match(Decision.IGNORE)
    best = candidates[0]
    runner_up, runner_up_score = "", 0.0
    if len(candidates) > 1:
        runner_up, runner_up_score = candidates[1].phrase, candidates[1].score
    if best.score < ask_score:
        decision = Decision.IGNORE
    elif best.score >= run_score and (
        best.score == 1 or best.score - runner_up_score >= _CLOSE_CALL
    ):
        decision = Decision.RUN
    else:
        decision = Decision.ASK
    return Match(
        decision, best.score, best.phrase, best.command, runner_up, runner_up_score, best.value
    )


class Matcher:
    def __init__(self, embed: Embed, run_score: float, ask_score: float) -> None:
        self._embed = embed
        self.run_score = run_score
        self.ask_score = ask_score
        self._phrases: list[_Phrase] = []
        self._vectors = np.empty((0, 0))
        self._sentences = Sentences(())

    def set_commands(self, commands: Sequence[Command]) -> None:
        self._sentences = Sentences(commands)
        phrases = []
        for command in commands:
            for original in command.phrases:
                slot = slot_of(original)
                if slot == TEXT:
                    continue
                text = normalize(original.replace(slot, EXAMPLES[slot]) if slot else original)
                phrases.append(_Phrase(original, slot, text, sound_key(text), command))
        embed = getattr(self._embed, "remember", self._embed)
        vectors = embed([p.text for p in phrases]) if phrases else np.empty((0, 0))
        self._phrases, self._vectors = phrases, vectors

    def match(self, heard: str) -> Match:
        return decide(self.rank(heard), self.run_score, self.ask_score)

    def rank(self, heard: str) -> list[Candidate]:
        """The commands that come closest, best first, each with the best of its phrases."""
        versions = self._prepare(heard)
        best: dict[int, Candidate] = {}
        if free := self._sentences.find(heard):
            said = fill_in(free.phrase, free.text)
            best[id(free.command)] = Candidate(free.score, said, free.command, free.text)
        negated = is_negated(heard)
        for index in self._promising(versions):
            phrase = self._phrases[index]
            version = versions.get(phrase.slot)
            if version is None:
                continue  # "go to slide" without a number is not "go to slide {number}"
            if negated and not is_negated(phrase.original):
                continue  # "don't go to the next slide" must never move the slide
            if are_opposites(version.text, phrase.text):
                continue
            if wants_something_else(version.text, phrase.text, bool(phrase.slot)):
                continue
            score = _combine(version.text, version.sound, phrase, float(version.meanings[index]))
            key = id(phrase.command)
            if key not in best or score > best[key].score:
                said = fill_in(phrase.original, version.value)
                best[key] = Candidate(score, said, phrase.command, version.value)
        return sorted(best.values(), key=lambda candidate: candidate.score, reverse=True)

    def _prepare(self, heard: str) -> dict[str, _Heard]:
        said: dict[str, tuple[str, int | None]] = {"": (normalize(heard), None)}
        for slot in {phrase.slot for phrase in self._phrases if phrase.slot}:
            if found := find_slot(slot, heard):
                said[slot] = (normalize(found.text), found.value)
        return {
            slot: _Heard(text, sound_key(text), self._vectors @ self._embed([text])[0], value)
            for slot, (text, value) in said.items()
            if text and self._phrases
        }

    def _promising(self, versions: dict[str, _Heard]) -> Sequence[int]:
        """Comparing every phrase in detail would take too long with a thousand of them."""
        if len(self._phrases) <= _COMPARED_IN_DETAIL:
            return range(len(self._phrases))
        rough = np.zeros(len(self._phrases))
        slots = np.array([phrase.slot for phrase in self._phrases])
        texts = [phrase.text for phrase in self._phrases]
        for slot, version in versions.items():
            spelling = process.cdist([version.text], texts, scorer=ratio)[0] / 100
            rough = np.where(slots == slot, np.maximum(spelling, version.meanings), rough)
        return np.argsort(-rough)[:_COMPARED_IN_DETAIL].tolist()


def _combine(text: str, sound: str, phrase: _Phrase, meaning: float) -> float:
    if text == phrase.text:
        return 1.0
    # Half of the score is the whole sentence, half is its key words one by one. Without the
    # second half, "close the window" passes for "close the slides".
    looks = (
        _similar(text, sound, phrase.text, phrase.sound) + _shared_words(text, phrase.text)
    ) / 2
    if sound == phrase.sound and len(sound) >= _DISTINCT_SOUND:
        looks = max(looks, _SAME_SOUND_SCORE)  # "necks light" is "next slide" said quickly
    if " " not in phrase.text:
        # One word means too many things: "next" is not "next week", "nest" or "exit".
        if sound == phrase.sound and vowels(text) == vowels(phrase.text):
            return _SAME_SOUND_SCORE
        return min(_ONE_WORD_LIMIT, looks)
    meaning = max(0.0, meaning)
    # Trust whichever view is more confident, but always let the other one hold it back.
    strong, weak = max(looks, meaning), min(looks, meaning)
    return min(0.99, 0.75 * strong + 0.25 * weak)


def _similar(text: str, sound: str, other_text: str, other_sound: str) -> float:
    spelling = ratio(text, other_text) / 100
    # Sound alone is too forgiving ("night" and "note" match), so it only assists spelling.
    return max(spelling, (spelling + ratio(sound, other_sound) / 100) / 2)


def _shared_words(text: str, other: str) -> float:
    """How well each side's key words are found on the other side, from 0 to 1."""
    mine = [(word, sound_key(word)) for word in key_words(text)]
    theirs = [(word, sound_key(word)) for word in key_words(other)]

    def found(some: list[tuple[str, str]], among: list[tuple[str, str]]) -> float:
        scores = [max(_similar(*a, *b) for b in among) for a in some]
        # One word that fits nowhere matters: "next question" is not "next slide".
        return (sum(scores) / len(scores) + min(scores)) / 2

    return (found(mine, theirs) + found(theirs, mine)) / 2
