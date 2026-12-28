"""Attendance by voice: "numbers 4 and 12 are absent", because names are often misheard.

It is saved after every sentence. What was said is never shown, and the assistant answers aloud
with numbers. Names are only said if the teacher asks who is absent.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime

from voiceassist.actions.by_number import (
    ABSENT,
    EVERYONE_IS_HERE,
    HERE,
    LATE,
    NO_NAMES,
    Marks,
    read_marks,
)
from voiceassist.actions.classroom import ClassList
from voiceassist.actions.errors import ActionError
from voiceassist.actions.modes import Mode
from voiceassist.actions.records import Attendance, Records
from voiceassist.core.numbers import Value
from voiceassist.core.text import normalize
from voiceassist.storage.shelf import Entry

_WHO = re.compile(r"who(?: is|s| was) (?:absent|missing|late|not here)")
_NOBODY = {"nobody", "no body", "no one", "none", "nobody today", "no one today"}
_NOTHING_YET = "There is no attendance of {} today yet. Say “take attendance”."


class RollCall(Mode):
    way_to_listen = "plain"
    is_private = speaks = True
    patience = 5 * 60.0

    def __init__(
        self,
        records: Records,
        current_class: Callable[[], ClassList],
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._records = records
        self._current_class = current_class
        self._clock = clock
        self._group = ClassList("", [])
        self._before: list[Attendance | None] = []  # for "scratch that"

    @property
    def explanation(self) -> str:  # type: ignore[override]  # other modes always say the same
        return (
            f"Attendance of {self._group.name}. Say “numbers 4 and 12 are absent”, “number 7 is "
            "late” or “everyone is here”, and “done” at the end."
        )

    def begin(self) -> "RollCall":
        self._group, self._before = self._current_class(), []
        return self

    @property
    def greeting(self) -> str:
        count = f"Attendance of {self._group.name}, {len(self._group.students)} students."
        if entry := self._today():
            return f"{count} {_summary(entry.value)} What has changed?"
        return f"{count} Who is absent?"

    def run(self, what: str, said: Value | None) -> str:
        """What can be said at any time, such as "number 12 is here now"."""
        if self._group.name != (group := self._current_class()).name:
            self._group, self._before = group, []
        self._group = group
        if what == "say":
            return self._tell()
        if not (reply := self.take(f"numbers {said} are {what}")):
            raise ActionError(NO_NAMES)
        self._records.write(self._group)
        return reply

    # --- The mode -----------------------------------------------------------------------

    def take(self, text: str) -> str:
        if _WHO.match(normalize(text)):
            return self._tell()
        entry = self._today()
        marks = read_marks(text)
        if marks is None and entry is None and normalize(text) in _NOBODY:
            marks = EVERYONE_IS_HERE  # It was the answer to "Who is absent?".
        if marks is None:
            return ""
        students = self._group.students
        for number in marks.students:
            if not 1 <= number <= len(students):
                raise ActionError(f"There is no number {number}. Please say that again.")
        old = entry.value if entry else Attendance(self._group.name, self._day, students)
        now = dict.fromkeys(old.absent, ABSENT) | dict.fromkeys(old.late, LATE)
        now = {name: status for name, status in now.items() if status not in marks.cleared}
        now |= {students[number - 1]: status for number, status in marks.students.items()}
        self._before.append(entry and entry.value)
        self._save(replace(old, students=students, **_lists(students, now)))
        return _echo(marks)

    def do(self, what: str) -> str:
        if what == "say":
            return self._tell()
        if what != "undo":
            return super().do(what)
        if not self._before:
            raise ActionError("There is nothing to take back.")
        if before := self._before.pop():
            self._save(before)
        elif entry := self._today():
            self._records.attendance.remove(entry.number)
        return "I took that back."

    def end(self) -> str:
        if (entry := self._today()) is None:
            return "I saved nothing, because you marked nobody and didn't say “everyone is here”."
        try:
            self._records.write(self._group)
        except ActionError as error:  # The record itself is safe.
            return f"Saved. {_summary(entry.value)} {error}"
        return f"Saved. {_summary(entry.value)}"

    @property
    def _day(self) -> str:
        return self._clock().date().isoformat()

    def _today(self) -> Entry[Attendance] | None:
        return self._records.attendance_on(self._group.name, self._clock().date())

    def _save(self, attendance: Attendance) -> None:
        shelf, entry = self._records.attendance, self._today()
        if entry:
            shelf.put(entry.number, attendance)
        else:
            shelf.add(attendance)

    def _tell(self) -> str:
        """With names, as somebody asked for them."""
        if (entry := self._today()) is None:
            raise ActionError(_NOTHING_YET.format(self._group.name))
        parts = [
            f"{status.capitalize()}: {', '.join(names)}."
            for status, names in ((ABSENT, entry.value.absent), (LATE, entry.value.late))
            if names
        ]
        return " ".join(parts) or "Everyone is here."


def _lists(students: Iterable[str], now: dict[str, str]) -> dict[str, list[str]]:
    """In the order of the class."""
    return {
        status: [name for name in students if now.get(name) == status] for status in (ABSENT, LATE)
    }


def _summary(attendance: Attendance) -> str:
    students, absent, late = map(len, (attendance.students, attendance.absent, attendance.late))
    here = (
        f"All {students} are here" if not absent else f"{students - absent} of {students} are here"
    )
    return f"{here}, {late} of them late." if late else f"{here}."


def _echo(marks: Marks) -> str:
    """What was understood, so that a mistake is noticed."""
    parts = []
    for status in (ABSENT, LATE, HERE):
        numbers = [str(number) for number, now in marks.students.items() if now == status]
        if numbers:
            *others, last = numbers
            text = f"{', '.join(others)} and {last} are" if others else f"{last} is"
            parts.append(f"{text} {status}")
    if marks.cleared == {ABSENT, LATE}:
        parts.append("everyone else is here" if parts else "everyone is here")
    elif marks.cleared:
        [status] = marks.cleared
        parts.append(f"nobody {'else ' if parts else ''}is {status}")
    text = ", and ".join(parts) or "everyone else is here"
    return f"{text[:1].upper()}{text[1:]}."
