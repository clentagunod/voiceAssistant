"""From sound to words, without hearing what nobody said.

A speech model that knows which phrases to expect starts to hear them everywhere: in two hours of
ordinary speech it wrote "Ana, go to the next slide" 64 times. So it listens without expecting
anything first, and gets a second look only if the name may be missing:
- A sentence that begins with a misheard name, such as "And a next slide", is read again by one
  that expects commands.
- A command without the name is read again by one that has never heard of the name. If even that
  one writes it down, it was said.
- While asleep, a small model has already heard the name; see audio/wake.py. Only then a second
  look may turn a word or two, such as "Oh no", into the name alone.
Both must agree on the rest of the words.
"""

import re
from collections.abc import Callable, Iterable

import numpy as np
from rapidfuzz.fuzz import ratio

from voiceassist.core.text import POLITE, rough_sound, words

_SAMPLE_RATE = 16_000
_SILENCE_SECONDS = 0.9  # before and after every sentence
_NAME_WORDS = 3  # a misheard name can become "and I'll" or "oh no"
_NAME_ALONE_WORDS = 2
_LIKE_THE_NAME = 66
_SAME_WORDS = 80
# Slower speech does not exist. Text with fewer words than this was made up.
_PATIENCE_SECONDS = 2.0
_SECONDS_PER_WORD = 0.9

_GREETINGS = POLITE | {"hi", "hello", "yo"}
_NAME_LAST_WORDS = 6
_NAME_SIMILARITY = 80


class Name:
    """The assistant's name, and the other ways in which it may be written down."""

    def __init__(self, name: str, aliases: Iterable[str] = ()) -> None:
        self.shown = name
        self._spellings = [n for n in (" ".join(words(a)) for a in (name, *aliases)) if n]
        self._sounds = {rough_sound(spelling) for spelling in self._spellings}
        # A short command can stick to the name, as in "AnaMute."
        self._glued = re.compile(rf"\b((?i:{'|'.join(self._spellings)}))(?=[A-Z])")

    def split_off(self, text: str) -> tuple[str, bool]:
        """The command without the name, and whether the name was mentioned.

        The command is what follows the name. If nothing does, a short sentence before it
        counts too, as in "Next slide, Ana".
        """
        spoken = self._glued.sub(r"\1 ", text).split()
        cleaned = ["".join(words(word)) for word in spoken]
        for end in range(len(spoken), 0, -1):
            for name in self._spellings:
                start = max(0, end - len(name.split()))
                if _is_name(" ".join(cleaned[start:end]), name):
                    if any(cleaned[end:]):
                        return " ".join(spoken[end:]), True
                    before = [word for word in cleaned[:start] if word]
                    short = len(before) <= _NAME_LAST_WORDS and not _GREETINGS.issuperset(before)
                    return (" ".join(before) if short else ""), True
        return text, False

    def may_begin(self, text: str) -> bool:
        """Whether the first words could be the name, misheard: "And a next slide"."""
        said = words(text)[:_NAME_WORDS]
        openings = [rough_sound(" ".join(said[: i + 1])) for i in range(len(said))]
        return any(ratio(o, sound) >= _LIKE_THE_NAME for o in openings for sound in self._sounds)


class Hearing:
    """Writes down what was said. `fits` tells whether some words are a known command, and
    `needs_name` whether they are one that does nothing without the name."""

    def __init__(
        self,
        transcribe: Callable[[np.ndarray], str],
        name: Name,
        fits: Callable[[str], bool],
        needs_name: Callable[[str], bool] = lambda _: False,
    ) -> None:
        self._transcribe = transcribe
        self._name = name
        self._fits = fits
        self._needs_name = needs_name

    def __call__(self, audio: np.ndarray, is_called: bool = False) -> str:
        """`is_called` means that something else heard the name in it as well."""
        seconds = len(audio) / _SAMPLE_RATE - _SILENCE_SECONDS
        text = self._transcribe(audio)
        look_again = self._second_look(text, is_called)
        if look_again and self._agrees(second := look_again(audio), text, is_called):
            text = second
        return text if _is_plausible(text, seconds) else ""

    def _second_look(self, text: str, is_called: bool) -> Callable[[np.ndarray], str] | None:
        if self._name.split_off(text)[1]:
            return None
        if is_called or self._name.may_begin(text):
            return getattr(self._transcribe, "expecting", None)
        plain = getattr(self._transcribe, "plain", None)
        return plain if plain and text and self._needs_name(text) else None

    def _agrees(self, second: str, first: str, is_called: bool) -> bool:
        """Whether the second text only differs in the name, and is something to do."""
        command, named = self._name.split_off(second)
        said, meant = words(first), " ".join(words(command))
        if not named or not meant:
            return named and is_called and len(said) <= _NAME_ALONE_WORDS
        rests = (" ".join(said[i:]) for i in range(_NAME_WORDS + 1))
        same = max(ratio(rest, meant) for rest in rests) >= _SAME_WORDS
        return same and self._fits(command)


def _is_plausible(text: str, seconds: float) -> bool:
    return seconds <= _PATIENCE_SECONDS + _SECONDS_PER_WORD * len(words(text))


def _is_name(heard: str, name: str) -> bool:
    if heard == name:
        return True
    # Short words are too easy to confuse ("any" and "Ana"), and so are other openings
    # ("banana" and "Anna").
    return len(heard) > 3 and heard[0] == name[0] and ratio(heard, name) >= _NAME_SIMILARITY
