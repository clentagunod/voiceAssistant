"""One list for notes and things to do. Each has a number."""

import re
from dataclasses import dataclass, replace

from voiceassist.actions.errors import ActionError
from voiceassist.core.numbers import Value
from voiceassist.core.text import by_name
from voiceassist.storage.shelf import Entry, Shelf

NOTES = "note"  # the shelf in the database
_MOST_READ = 7
_BUY = re.compile(r"^by\b", re.IGNORECASE)  # It sounds the same, but no task begins with "by".


@dataclass(frozen=True)
class Note:
    text: str
    is_done: bool = False


class Notes:
    def __init__(self, shelf: Shelf[Note]) -> None:
        self._shelf = shelf

    def do(self, what: str, said: Value | None) -> str:
        match what:
            case "add":
                text = _BUY.sub("buy", str(said))
                number = self._shelf.add(Note(text[:1].upper() + text[1:]))
                return f"Number {number}: {text}."
            case "done":
                entry = self._find(said)
                self._shelf.put(entry.number, replace(entry.value, is_done=True))
                left = len(self.open())
                return f"Number {entry.number} is done. {_count(left)}."
            case "remove":
                entry = self._find(said)
                self._shelf.remove(entry.number)
                return f"Number {entry.number} is gone."
            case "tidy":
                done = [entry for entry in self._shelf.all() if entry.value.is_done]
                for entry in done:
                    self._shelf.remove(entry.number)
                return f"I removed {len(done)} finished ones." if done else "Nothing is finished."
        return self.list()

    def open(self) -> list[Entry[Note]]:
        return [entry for entry in self._shelf.all() if not entry.value.is_done]

    def list(self) -> str:
        entries = self.open()
        if not entries:
            return "There is nothing on your list."
        texts = [f"{entry.number}: {entry.value.text}." for entry in entries[:_MOST_READ]]
        more = len(entries) - _MOST_READ
        rest = f" And {more} more on the Organizer page." if more > 0 else ""
        return f"On your list. {' '.join(texts)}{rest}"

    def _find(self, said: Value | None) -> Entry[Note]:
        entries = self._shelf.all()
        if isinstance(said, int):
            found = next((entry for entry in entries if entry.number == said), None)
        else:
            found = by_name(said or "", self.open(), lambda entry: entry.value.text)
        if found is None:
            what = f"number {said}" if isinstance(said, int) else f"“{said}”"
            raise ActionError(f"There is no {what} on your list.")
        return found


def _count(left: int) -> str:
    return {0: "That was the last one", 1: "One is left"}.get(left, f"{left} are left")
