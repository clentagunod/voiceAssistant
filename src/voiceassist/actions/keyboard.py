"""Typing by voice: free text, letters one by one, dictation, and texts that were saved before.

It types into the window that was used last. What was typed is only kept here in memory, for
"scratch that" and for reading it back.
"""

import re
from dataclasses import dataclass

from voiceassist.actions.desktop import Desktop
from voiceassist.actions.errors import ActionError
from voiceassist.actions.modes import Mode
from voiceassist.core.spelling import say_letters, spell
from voiceassist.core.text import SMALL_NUMBERS, by_name, words
from voiceassist.storage.shelf import Shelf

TEXTS = "text"  # the shelf in the database
_NOT_LETTERS = "I didn't get that. Say it like “B as in boy” or “capital B”."
_NOTHING_TYPED = "I haven't typed anything yet."
_LONGEST_REPEAT = 300  # characters that are read back

_KEYS = {
    "control": "ctrl",
    "ctrl": "ctrl",
    "shift": "shift",
    "alt": "alt",
    "windows": "super",
    "super": "super",
    "return": "enter",
    "enter": "enter",
    "escape": "escape",
    "tab": "tab",
    "space": "space",
    "backspace": "backspace",
    "delete": "delete",
    "insert": "insert",
    "home": "home",
    "end": "end",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "plus": "plus",
    "minus": "minus",
}
_LONG_KEYS = {
    "page up": "pageup",
    "page down": "pagedown",
    "space bar": "space",
    "print screen": "Print",
}
_HELD = {"ctrl", "shift", "alt", "super"}
_AROUND_KEYS = {"the", "key", "keys", "and", "letter", "arrow", "button"}

# Said on their own, these are signs. Inside a sentence they are words: "the Jurassic period".
_SIGNS = {
    "comma": ",",
    "period": ".",
    "full stop": ".",
    "question mark": "?",
    "exclamation mark": "!",
    "exclamation point": "!",
    "colon": ":",
    "semicolon": ";",
}
_ENDS_A_SENTENCE = (".", "!", "?", ":", "\n")
_LINES = re.compile(r"[\s,.]*\b(?:(\w+) )?new (line|paragraph)\b[\s,.]*", re.IGNORECASE)
_A_THING = {"a", "the", "this", "that", "each", "every", "another", "one"}
_LINE, _PARAGRAPH = "shift+enter", "enter"  # In a chat, Enter alone would already send it.
_MY = "my "


@dataclass(frozen=True)
class SavedText:
    name: str  # what to say after "insert my"
    text: str


class Typist:
    def __init__(self, desktop: Desktop, texts: Shelf[SavedText]) -> None:
        self._desktop = desktop
        self._texts = texts
        self._typed: list[str] = []  # the pieces, for taking back the last one

    @property
    def before(self) -> str:
        """The last piece."""
        return self._typed[-1] if self._typed else ""

    def begin(self) -> None:
        self._typed.clear()

    def type(self, what: str, said: str) -> str:
        """text: as it was said. letters: spelled. saved: a text by its name."""
        if what == "letters":
            text, problem = spell(said), _NOT_LETTERS
        elif what == "saved":
            text = self._saved(said)
            problem = f"There is no saved text called “{said}”. Add it on the Organizer page."
        else:
            # "Type my address" means the saved one, if there is one.
            is_mine = said.lower().startswith(_MY)
            text, problem = (is_mine and self._saved(said[len(_MY) :])) or said, ""
        if text is None:
            raise ActionError(problem)
        self.write(text)
        return ""

    def write(self, text: str) -> None:
        for number, line in enumerate(text.split("\n")):
            if number:
                self._desktop.press(_LINE)
            self._desktop.write(line)
        self._typed.append(text)

    def press(self, keys: str) -> None:
        """A line break, which can be taken back like a letter."""
        self._desktop.press(keys)
        self._typed.append("\n")

    def do(self, what: str) -> str:
        """What can be said between two pieces."""
        if what in ("newline", "paragraph"):
            self.press(_LINE if what == "newline" else _PARAGRAPH)
            return ""
        if not self._typed:
            raise ActionError(_NOTHING_TYPED)
        if what == "undo":
            self.erase(len(self._typed.pop()))
        return ""

    def erase(self, letters: int) -> None:
        self._desktop.press(" ".join(["backspace"] * letters))

    def everything(self) -> str:
        return "".join(self._typed)

    def _saved(self, name: str) -> str | None:
        saved = [entry.value for entry in self._texts.all()]
        found = by_name(name, saved, lambda text: text.name)
        return found.text if found else None


class Spelling(Mode):
    """Types letters, one by one or several at once. Nobody else gets to see what they are."""

    explanation = (
        "Spelling. Say “capital B” or “B as in boy”, “scratch that” to take one back, and "
        "“stop spelling” at the end."
    )
    way_to_listen = "spelling"
    is_private = True
    patience = 60.0

    def __init__(self, typist: Typist) -> None:
        self._typist = typist
        typist.begin()

    def take(self, text: str) -> str:
        letters = spell(text)
        if letters is None:
            raise ActionError(_NOT_LETTERS)
        self._typist.write(letters)
        return f"Typed {_count(letters, 'character')}."

    def do(self, what: str) -> str:
        if what == "say":
            if not (typed := self._typist.everything()):
                raise ActionError(_NOTHING_TYPED)
            return f"{say_letters(typed)}."
        return self._typist.do(what)

    def end(self) -> str:
        typed = self._typist.everything()
        self._typist.begin()  # It may have been a password, so don't keep it.
        return f"Typed {_count(typed, 'character')}."


class Dictation(Mode):
    """Types whole sentences."""

    explanation = (
        "Typing what you say. “New line” and “new paragraph” work too, “scratch that” takes the "
        "last part back, and “stop dictation” ends it."
    )
    way_to_listen = "written"

    def __init__(self, typist: Typist) -> None:
        self._typist = typist
        typist.begin()

    def take(self, text: str) -> str:
        for part in _with_line_breaks(text):
            if part in (_LINE, _PARAGRAPH):
                self._typist.press(part)
                continue
            before = self._typist.before
            if sign := _SIGNS.get(" ".join(words(part))):
                if before.endswith((*_SIGNS.values(),)):
                    self._typist.erase(1)  # Speech recognition ended the sentence too early.
                self._typist.write(sign)
            elif written := _continue(before, part):
                self._typist.write(written)
        return ""

    def do(self, what: str) -> str:
        if what == "say":
            if not (typed := self._typist.before):
                raise ActionError(_NOTHING_TYPED)
            return typed[-_LONGEST_REPEAT:].strip()
        return self._typist.do(what)

    def end(self) -> str:
        return f"Typed {_count(words(self._typist.everything()), 'word')}."


def keys_in(said: str) -> str | None:
    """ "control shift T" -> "ctrl+shift+t". None if this is not about keys."""
    text = " ".join(words(said))
    for spoken, key in _LONG_KEYS.items():
        text = re.sub(rf"\b{spoken}\b", key, text)
    text = re.sub(r"\bplus (?=\w)", "", text)  # "control plus S", but not "control plus"
    spoken = [word for word in text.split() if word not in _AROUND_KEYS]
    keys = [_key(word) for word in spoken]
    if len(keys) > 1 and keys[-2] == "f" and (number := _number(spoken[-1])):
        keys[-2:] = [f"F{number}"]  # "F five"
    if not keys or None in keys or not _HELD.issuperset(keys[:-1]):
        return None
    return "+".join(filter(None, keys))


def _key(word: str) -> str | None:
    if word in _KEYS:
        return _KEYS[word]
    if word in _LONG_KEYS.values():
        return word
    if re.fullmatch(r"f\d{1,2}", word):
        return word.upper()
    # "Press OK" is about a button, so a letter must be written as one.
    digit = SMALL_NUMBERS.get(word, 10)
    return word if len(word) == 1 else str(digit) if digit < 10 else None


def _number(word: str) -> int:
    """1 to 12, or 0."""
    number = int(word) if word.isdecimal() else SMALL_NUMBERS.get(word, 0)
    return number if number <= 12 else 0


def _with_line_breaks(text: str) -> list[str]:
    """Split at "new line", unless this is about one, as in "start a new line"."""
    parts, start = [], 0
    for found in _LINES.finditer(text):
        word, kind = found[1], found[2].lower()
        if word and word.lower() in _A_THING:
            continue
        parts.append(text[start : found.end(1) if word else found.start()])
        parts.append(_LINE if kind == "line" else _PARAGRAPH)
        start = found.end()
    return [part for part in (*parts, text[start:]) if part.strip()]


def _continue(before: str, text: str) -> str:
    """How the next words look after what is already there."""
    text = text.strip().rstrip("…")
    text = text[:-3] if text.endswith("...") else text
    if not before or not text:
        return text
    if not before.endswith(_ENDS_A_SENTENCE) and re.match(r"[A-Z][a-z]", text):
        text = text[0].lower() + text[1:]
    return text if before.endswith("\n") else f" {text}"


def _count(things: str | list[str], name: str) -> str:
    return f"{len(things)} {name}{'' if len(things) == 1 else 's'}"
