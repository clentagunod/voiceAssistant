"""What is different each time in a sentence: a number, a length of time, or free text.

A phrase such as "go to slide {number}" is compared with what was heard after both got the same
example number, so the matcher only sees "go to slide five" twice. Free text, as in "search google
for {text}", is found by sentences.py.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from voiceassist.core.text import POLITE, SMALL_NUMBERS, words

NUMBER = "{number}"
DURATION = "{duration}"
TEXT = "{text}"
EXAMPLES = {NUMBER: "five", DURATION: "five minutes"}
QUESTIONS = {NUMBER: "Which number?", DURATION: "For how many minutes?", TEXT: "What exactly?"}

Value = int | str  # a number, seconds, or free text

_ORDINALS = {
    word: value
    for value, word in enumerate(
        ("second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
        + ("eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth")
        + ("seventeenth", "eighteenth", "nineteenth", "twentieth"),
        start=2,
    )
}
# What speech recognition may write for a number at the end: "go to slide to".
SOUNDS_LIKE = {"won": 1, "to": 2, "too": 2, "tree": 3, "for": 4, "fore": 4, "ate": 8}
# After these, "one" stands for a thing: "this one", "the next one", "the one before".
_BEFORE_A_THING = (
    {"this", "that", "the"}
    | {"another", "which", "any", "each", "every", "no"}
    | {"next", "previous", "first", "last", "other", "same", "new"}
)
_UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600}
_OTHER_WORDS_FOR_TIMES = (
    (re.compile(r"(\d+)\.5\b"), r"\1 and a half"),
    (re.compile(r"\b(?:three|3) quarters of an hour\b", re.IGNORECASE), "45 minutes"),
    (re.compile(r"\b(?:(?:a|one) )?quarter (?:of an )?hour\b", re.IGNORECASE), "15 minutes"),
    (re.compile(r"\bhalf of an hour\b", re.IGNORECASE), "30 minutes"),
    (re.compile(r"\b(?:an|one|1) hour and a quarter\b", re.IGNORECASE), "75 minutes"),
    (re.compile(r"\ba couple of (?=minutes|hours)", re.IGNORECASE), "2 "),
    (re.compile(r"\banother (minute|hour)\b", re.IGNORECASE), r"1 \1 more"),
    (re.compile(r"\bmore ((?:second|minute|hour)s?)\b", re.IGNORECASE), r"\1 more"),
)
_LONGEST_DIGITS = 4
# What may stand next to the number in an answer. Anything else is a new command.
_AROUND_AN_ANSWER = (
    POLITE
    | {"slide", "page", "number", "size", "percent", "minutes", "minute"}
    | {"to", "for", "make", "it", "about"}
)


@dataclass(frozen=True)
class Found:
    """A number that was heard."""

    value: int
    text: str  # the sentence with the example in its place


def find_number(text: str) -> Found | None:
    """The first whole number in a sentence."""
    said = words(text)
    for start in range(len(said)):
        if said[start] == "one" and start and said[start - 1] in _BEFORE_A_THING:
            continue
        if number := ordinal_at(said, start) or number_at(said, start):
            return _found(said, start, *number, NUMBER)
    if len(said) > 1 and said[-1] in SOUNDS_LIKE:
        return _found(said, len(said) - 1, SOUNDS_LIKE[said[-1]], len(said), NUMBER)
    return None


def find_duration(text: str) -> Found | None:
    """The first length of time in a sentence, in seconds."""
    said = words(with_clear_times(text))
    first = next(durations_in(said), None)
    if first is None:
        return None
    seconds, start, end = first
    return _found(said, start, seconds, end, DURATION)


def with_clear_times(text: str) -> str:
    """ "Half of an hour" as "30 minutes", and other ways that durations_in doesn't know."""
    for pattern, clearer in _OTHER_WORDS_FOR_TIMES:
        text = pattern.sub(clearer, text)
    return text


def durations_in(said: list[str]) -> Iterator[tuple[int, int, int]]:
    """Every length of time: its seconds, and the places where it begins and ends."""
    start = 0
    while start < len(said):
        seconds, end = 0, start
        while part := duration_at(said, end):
            seconds, end = seconds + part[0], part[1]
            if end < len(said) and said[end] == "and" and duration_at(said, end + 1):
                end += 1
        if seconds:
            yield seconds, start, end
        start = max(end, start + 1)


def slot_of(phrase: str) -> str:
    """What a phrase waits for: "{number}", "{duration}", "{text}" or ""."""
    return next((slot for slot in QUESTIONS if slot in phrase), "")


def find_slot(slot: str, text: str) -> Found | None:
    return find_number(text) if slot == NUMBER else find_duration(text)


def find_answer(slot: str, text: str) -> Value | None:
    """The answer to one of the QUESTIONS, or None if this is something else."""
    if slot == TEXT:
        return text.strip() or None
    found = find_slot(slot, text)
    value = found.value if found else None
    if not found:  # "Five" is enough. The word in front lets "to" count as 2 and "for" as 4.
        found = find_number(f"number {text}")
        value = found and found.value * (60 if slot == DURATION else 1)
    around = set(words(found.text)) - set(EXAMPLES[slot].split()) if found else set()
    return value if around <= _AROUND_AN_ANSWER else None


def fill_in(phrase: str, value: Value | None) -> str:
    """ "go to slide {number}" -> "go to slide 5"."""
    slot = slot_of(phrase)
    if value is None or not slot:
        return phrase
    return phrase.replace(slot, say_duration(value) if slot == DURATION else str(value))


def example(phrase: str) -> str:
    """ "go to slide {number}" -> "go to slide 5", for showing what to say."""
    return fill_in(phrase, {NUMBER: 5, DURATION: 300, TEXT: "…"}.get(slot_of(phrase)))


def say_duration(seconds: int) -> str:
    """For a spoken reply: 90 -> "1 minute and 30 seconds"."""
    parts = []
    for unit, size in (("hour", 3600), ("minute", 60), ("second", 1)):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count} {unit}{'s' if count > 1 else ''}")
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _found(said: list[str], start: int, value: int, end: int, kind: str) -> Found:
    return Found(value, " ".join([*said[:start], EXAMPLES[kind], *said[end:]]))


def number_at(said: list[str], at: int) -> tuple[int, int] | None:
    """The number that starts at this word, and the place after it."""
    word = said[at] if at < len(said) else ""
    if word.isdecimal() and word.isascii() and len(word) <= _LONGEST_DIGITS:
        return int(word), at + 1
    after = said[at + 1] if at + 1 < len(said) else ""
    if after == "hundred" and (word == "a" or 0 < SMALL_NUMBERS.get(word, 0) < 10):
        hundreds = 100 * SMALL_NUMBERS.get(word, 1)
        rest = at + 3 if said[at + 2 : at + 3] == ["and"] else at + 2
        more = _below_hundred(said, rest)
        return (hundreds + more[0], more[1]) if more else (hundreds, at + 2)
    return _below_hundred(said, at)


def _below_hundred(said: list[str], at: int) -> tuple[int, int] | None:
    value = SMALL_NUMBERS.get(said[at]) if at < len(said) else None
    if value is None:
        return None
    ones = SMALL_NUMBERS.get(said[at + 1], 0) if at + 1 < len(said) else 0
    return (value + ones, at + 2) if value >= 20 and 0 < ones < 10 else (value, at + 1)


def ordinal_at(said: list[str], at: int) -> tuple[int, int] | None:
    """ "third" or "21st", as in "the third slide". "First" has its own commands."""
    if short := re.fullmatch(r"(\d{1,4})(?:st|nd|rd|th)", said[at], re.ASCII):
        return int(short[1]), at + 1
    if value := _ORDINALS.get(said[at]):
        return value, at + 1
    tens, last = SMALL_NUMBERS.get(said[at], 0), said[at + 1] if at + 1 < len(said) else ""
    ones = 1 if last == "first" else _ORDINALS.get(last, 0)
    return (tens + ones, at + 2) if tens >= 20 and 0 < ones < 10 else None


def duration_at(said: list[str], at: int) -> tuple[int, int] | None:
    """One amount and its unit: "five minutes", "half an hour", "a minute and a half"."""
    if said[at : at + 2] in (["half", "a"], ["half", "an"]):
        unit = _unit(said, at + 2)
        return (unit // 2, at + 3) if unit else None
    amount = number_at(said, at)
    if amount is None:
        amount = (1, at + 1) if said[at : at + 1] in (["a"], ["an"]) else None
    if amount is None:
        return None
    count, end = amount
    half = [["and", "a", "half"], ["and", "half"]]
    halves = next((h for h in half if said[end : end + len(h)] == h), [])
    unit = _unit(said, end + len(halves))
    if not unit:
        return None
    end += len(halves) + 1
    if not halves and said[end : end + 3] == half[0] and not _unit(said, end + 3):
        halves, end = half[0], end + 3
    return count * unit + (unit // 2 if halves else 0), end


def _unit(said: list[str], at: int) -> int:
    return _UNITS.get(said[at].removesuffix("s"), 0) if at < len(said) else 0
