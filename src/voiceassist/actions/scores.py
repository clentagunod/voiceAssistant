"""Scores by voice: "number 12 has 18", while the hands are on the papers.

Every score is repeated aloud, so that a misheard number is noticed, and it is saved at once. The
window never shows any of it, because it may be on the projector.
"""

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from statistics import mean

from voiceassist.actions.by_number import Points, read_number, read_scores
from voiceassist.actions.classroom import ClassList
from voiceassist.actions.errors import ActionError
from voiceassist.actions.modes import Mode
from voiceassist.actions.records import Records, ScoreSheet
from voiceassist.core.text import normalize
from voiceassist.storage.shelf import Entry

_WHO = {"who is missing", "which numbers are missing", "who is left", "who has no score"}
_OUT_OF = re.compile(r"[\s,]*\bout of ([\w\s.]+)$", re.IGNORECASE)
_HOW_MANY = "Out of how many points?"


class ScoreEntry(Mode):
    way_to_listen = "plain"
    is_private = speaks = True
    patience = 10 * 60.0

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
        self._name = ""
        self._highest: Points = 0
        self._student: int | None = None  # who was named, while the points are still to come
        # For "scratch that": what every sentence has changed, and what was there before.
        self._before: list[list[tuple[int, Points | None]]] = []

    @property
    def explanation(self) -> str:  # type: ignore[override]  # other modes always say the same
        return (
            f"Scores of {self._name}. Say “number 12 has 18”, “scratch that” to take one back, "
            "and “done” at the end."
        )

    def begin(self, said: str) -> "ScoreEntry":
        """`said` is what the scores are for, such as "quiz 3 out of 20"."""
        name, highest = said, None
        if (found := _OUT_OF.search(said)) and (highest := read_number(found[1])):
            name = said[: found.start()]
        name = " ".join(name.split()).strip(" .,")
        if not name:
            raise ActionError("Say what the scores are for, such as “quiz 3”.")
        self._group = self._current_class()
        self._student, self._before = None, []
        self._highest = 0
        self._name = name[:1].upper() + name[1:]
        if entry := self._sheet():
            self._name, self._highest = entry.value.name, entry.value.highest
        if highest:
            self._change_highest(highest)
        return self

    @property
    def greeting(self) -> str:
        what = f"{self._name} of {self._group.name}"
        if not self._highest:
            return f"{what}. {_HOW_MANY}"
        entry = self._sheet()
        count = f" {_count(len(entry.value.scores))} so far." if entry else ""
        return f"{what}, out of {self._highest}.{count} Go ahead."

    # --- The mode -----------------------------------------------------------------------

    def take(self, text: str) -> str:
        if normalize(text) in _WHO:
            return _without(self._missing())
        if not self._highest and (highest := read_number(text)):
            self._change_highest(highest)
            return f"Out of {highest}. Go ahead."
        students = self._group.students
        waiting = self._student is not None
        found = read_scores(text, len(students), self._highest, waiting)
        if found is None:
            return ""
        if found.highest:
            self._change_highest(found.highest)
        if found.student is not None:
            self._check_student(found.student)
            self._student = found.student
            return ""
        if not found.pairs:
            return f"Out of {self._highest}."
        if not self._highest:
            raise ActionError(_HOW_MANY)
        pairs = [
            (self._student if who == 0 and waiting else who, points) for who, points in found.pairs
        ]
        for who, points in pairs:
            self._check_student(who)
            if points is not None and points > self._highest:
                raise ActionError(f"{points} is more than {self._highest}. Please say that again.")
        self._student = None
        self._before.append([])
        return " ".join(self._put(who, points) for who, points in pairs)

    def do(self, what: str) -> str:
        if what != "undo":
            return super().do(what)
        if not self._before:
            raise ActionError("There is nothing to take back.")
        replies = []
        for who, points in reversed(self._before.pop()):
            self._save(who, points)
            now = "no score now" if points is None else f"{points} again"
            replies.append(f"{who} has {now}.")
        return " ".join(replies)

    def end(self) -> str:
        entry = self._sheet()
        if entry is None or not entry.value.scores:
            return "There are no scores yet, so nothing was saved."
        # The window and the history show this, so it must not tell what somebody has.
        scores, missing = entry.value.scores, len(self._missing())
        text = f"Saved. {_count(len(scores))}"
        if missing:
            text += f", and {missing} student{'' if missing == 1 else 's'} without one"
        text += "."
        if len(scores) > 1:
            text += f" The average is {round(mean(scores.values()), 1):g} of {self._highest}."
        try:
            self._records.write(self._group)
        except ActionError as error:  # The scores themselves are safe.
            return f"{text} {error}"
        return text

    def _sheet(self) -> Entry[ScoreSheet] | None:
        return self._records.score_sheet(self._group.name, self._name)

    def _check_student(self, who: int) -> None:
        if not 1 <= who <= len(self._group.students):
            raise ActionError(f"There is no number {who}. Please say that again.")

    def _change_highest(self, highest: Points) -> None:
        if entry := self._sheet():
            if any(points > highest for points in entry.value.scores.values()):
                raise ActionError(f"Somebody already has more than {highest}.")
            self._records.scores.put(entry.number, replace(entry.value, highest=highest))
        self._highest = highest

    def _put(self, who: int, points: Points | None) -> str:
        old = self._save(who, points)
        self._before[-1].append((who, old))
        if points is None:
            return f"{who} has no score."
        changed = f" now, not {old}" if old not in (None, points) else ""
        return f"{who} has {points}{changed}."

    def _save(self, who: int, points: Points | None) -> Points | None:
        """Returns what it was before."""
        entry, name = self._sheet(), self._group.students[who - 1]
        day = self._clock().date().isoformat()
        sheet = (
            entry.value if entry else ScoreSheet(self._group.name, self._name, day, self._highest)
        )
        scores = dict(sheet.scores)
        old = scores.pop(name, None)
        if points is not None:
            scores[name] = points
        shelf = self._records.scores
        if entry:
            shelf.put(entry.number, replace(sheet, scores=scores))
        else:
            shelf.add(replace(sheet, scores=scores))
        return old

    def _missing(self) -> list[int]:
        entry = self._sheet()
        scores = entry.value.scores if entry else {}
        everyone = enumerate(self._group.students, start=1)
        return [number for number, name in everyone if name not in scores]


def _without(students: list[int]) -> str:
    if not students:
        return "Everyone has a score."
    *others, last = map(str, students)
    return f"{', '.join(others)} and {last} have none." if others else f"{last} has none."


def _count(scores: int) -> str:
    return f"{scores} score{'' if scores == 1 else 's'}"
