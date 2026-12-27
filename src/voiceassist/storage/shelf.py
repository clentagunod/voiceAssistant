"""Saved lists of small things, such as files, reminders or a class. Each has its own number."""

import json
from dataclasses import asdict, dataclass
from typing import Any

from voiceassist.storage.database import Database


@dataclass(frozen=True)
class Entry[T]:
    number: int
    value: T


class Shelf[T]:
    """All saved things of one kind. `type` is the dataclass that describes one of them."""

    def __init__(self, database: Database, kind: str, type: type[T]) -> None:
        self._database = database
        self._kind = kind
        self._type = type

    def all(self) -> list[Entry[T]]:
        rows = self._database.entries(self._kind)
        return [Entry(number, self._type(**json.loads(data))) for number, data in rows]

    def get(self, number: int) -> T | None:
        return next((entry.value for entry in self.all() if entry.number == number), None)

    def add(self, value: T) -> int:
        """Save it under the first number that is free, and return that number."""
        return self._database.add_entry(self._kind, _packed(value))

    def put(self, number: int, value: T) -> None:
        """Save it under this number, in place of what was there."""
        self._database.put_entry(self._kind, number, _packed(value))

    def remove(self, number: int) -> bool:
        return self._database.remove_entry(self._kind, number)

    def clear(self) -> None:
        self._database.clear_entries(self._kind)


def _packed(value: Any) -> str:
    return json.dumps(asdict(value), ensure_ascii=False)
