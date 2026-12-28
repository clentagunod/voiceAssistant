"""What is kept about a class: who was absent, and who has how many points.

The names of the students stand in every record, not their numbers. So a student who joins later
never gets what belongs to someone else. The spreadsheet is only a copy of these records. None of
this ever goes to the AI model, the history or the log.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from statistics import mean

from voiceassist.actions.by_number import Points
from voiceassist.actions.classroom import ClassList
from voiceassist.actions.errors import ActionError
from voiceassist.actions.machine import known_folder
from voiceassist.actions.spreadsheet import (
    BOLD,
    CENTER,
    PERCENT,
    Cell,
    Sheet,
    column,
    is_unchanged,
    write_spreadsheet,
)
from voiceassist.core.text import SMALL_NUMBERS, words
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Entry, Shelf

ATTENDANCE, SCORES = "attendance", "scores"  # the shelves in the database

_FOLDER = "Class records"  # in the Documents folder
_NOT_IN_A_NAME = re.compile(r'[\x00-\x1f/\\:*?"<>|]+')
_HERE, _ABSENT, _LATE = "P", "A", "L"  # in the spreadsheet
_LEGEND = f"{_HERE}: here, {_ABSENT}: absent, {_LATE}: late. Empty: not in the class on that day."


@dataclass(frozen=True)
class Attendance:
    class_name: str
    day: str  # "2026-12-28"
    students: list[str]  # everyone who was in the class on that day
    absent: list[str] = field(default_factory=list)
    late: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ScoreSheet:
    class_name: str
    name: str  # such as "Quiz 3"
    day: str
    highest: Points  # what was possible
    scores: dict[str, Points] = field(default_factory=dict)


class Records:
    def __init__(self, database: Database) -> None:
        self.attendance = Shelf(database, ATTENDANCE, Attendance)
        self.scores = Shelf(database, SCORES, ScoreSheet)

    def attendance_on(self, class_name: str, day: date) -> Entry[Attendance] | None:
        wanted = (class_name, day.isoformat())
        entries = self.attendance.all()
        return next((e for e in entries if (e.value.class_name, e.value.day) == wanted), None)

    def score_sheet(self, class_name: str, name: str) -> Entry[ScoreSheet] | None:
        """ "Quiz three" is "Quiz 3"."""
        entries = (e for e in self.scores.all() if e.value.class_name == class_name)
        return next((e for e in entries if _key(e.value.name) == _key(name)), None)

    def rename_class(self, old: str, new: str) -> None:
        self._change(old, lambda record: replace(record, class_name=new))

    def rename_student(self, class_name: str, old: str, new: str) -> None:
        def names(everyone: Iterable[str]) -> list[str]:
            return [new if name == old else name for name in everyone]

        def renamed(record: Attendance | ScoreSheet) -> Attendance | ScoreSheet:
            if isinstance(record, ScoreSheet):
                scores = dict(zip(names(record.scores), record.scores.values(), strict=True))
                return replace(record, scores=scores)
            lists = {part: names(getattr(record, part)) for part in ("students", "absent", "late")}
            return replace(record, **lists)

        self._change(class_name, renamed)

    def write(self, group: ClassList) -> Path:
        """Save the copy, and never over a file that somebody else has changed or opened."""
        attendance = [e.value for e in self.attendance.all() if e.value.class_name == group.name]
        scores = [e.value for e in self.scores.all() if e.value.class_name == group.name]
        sheets = []
        if attendance:
            sheets.append(_attendance(group, sorted(attendance, key=lambda record: record.day)))
        if scores:
            sheets.append(_scores(group, sorted(scores, key=lambda record: record.day)))
        if not sheets:
            raise ActionError(f"There are no records of {group.name} yet.")
        try:
            folder = known_folder("DOCUMENTS") / _FOLDER
            folder.mkdir(exist_ok=True)
            path = _place(folder, group.name)
            write_spreadsheet(path, group.name, sheets)
        except OSError:
            raise ActionError("I couldn't write the spreadsheet. Is the disk full?") from None
        return path

    def _change(
        self, class_name: str, change: Callable[[Attendance | ScoreSheet], Attendance | ScoreSheet]
    ) -> None:
        for shelf in (self.attendance, self.scores):
            for entry in shelf.all():
                if entry.value.class_name == class_name:
                    shelf.put(entry.number, change(entry.value))


def _key(name: str) -> list[str]:
    return [str(SMALL_NUMBERS.get(word, word)) for word in words(name)]


def _place(folder: Path, name: str) -> Path:
    file = _NOT_IN_A_NAME.sub("-", name).strip(" .") or "Class"
    for number in range(1, 1000):
        path = folder / (f"{file}.ods" if number == 1 else f"{file} ({number}).ods")
        is_open = path.with_name(f".~lock.{path.name}#").exists()
        if not path.exists() or (is_unchanged(path, name) and not is_open):
            return path
    raise ActionError("There are too many spreadsheets of this class.")


# --- The spreadsheet ------------------------------------------------------------------------


def everyone_in(group: ClassList, records: Iterable[Iterable[str]]) -> list[tuple[int | None, str]]:
    """The class with its numbers, and after that whoever has left it."""
    left = dict.fromkeys(name for names in records for name in names)
    others = [name for name in left if name not in group.students]
    return [*enumerate(group.students, start=1), *((None, name) for name in others)]


def _range(first: tuple[int, int], last: tuple[int, int], fixed_row: bool = False) -> str:
    """Cells from one column and row to another, both counted from 0."""
    sign = "$" if fixed_row else ""
    return ":".join(f".{column(x)}{sign}{y + 1}" for x, y in (first, last)).join("[]")


def _attendance(group: ClassList, days: Sequence[Attendance]) -> Sheet:
    everyone = everyone_in(group, (day.students for day in days))
    first_day, last_day = 4, 3 + len(days)
    first, last = 1, len(everyone)
    rows = [[Cell(text, BOLD) for text in ("No.", "Student", "Absent", "Late")]]
    rows[0] += [Cell(say_day(record.day), BOLD) for record in days]
    marks = [[_mark(name, day) for day in days] for _, name in everyone]
    for y, ((number, name), row) in enumerate(zip(everyone, marks, strict=True), start=first):
        place = _range((first_day, y), (last_day, y))
        counts = [
            Cell(row.count(mark), CENTER, f'COUNTIF({place};"{mark}")') for mark in (_ABSENT, _LATE)
        ]
        cells = [Cell(mark or None, CENTER) for mark in row]
        rows.append([Cell(number, CENTER), Cell(name), *counts, *cells])
    absent = [
        Cell(
            sum(row[x] == _ABSENT for row in marks),
            CENTER,
            f'COUNTIF({_range((first_day + x, first), (first_day + x, last))};"{_ABSENT}")',
        )
        for x in range(len(days))
    ]
    rows += [[Cell(), Cell("Absent", BOLD), Cell(), Cell(), *absent], [], [Cell(), Cell(_LEGEND)]]
    return Sheet("Attendance", rows, (0.5, 2.5, 0.8, 0.8, 1.1), (1, 2))


def _mark(name: str, day: Attendance) -> str:
    if name in day.absent:
        return _ABSENT
    if name in day.late:
        return _LATE
    return _HERE if name in day.students else ""


def _scores(group: ClassList, sheets: Sequence[ScoreSheet]) -> Sheet:
    everyone = everyone_in(group, (sheet.scores for sheet in sheets))
    left, right = 3, 2 + len(sheets)
    first, last = 3, 2 + len(everyone)
    possible = _range((left, 2), (right, 2), fixed_row=True)
    rows = [
        [Cell(text, BOLD) for text in ("No.", "Student", "Average", *(s.name for s in sheets))],
        [Cell(), Cell("Date"), Cell(), *(Cell(say_day(sheet.day)) for sheet in sheets)],
        [Cell(), Cell("Points possible"), Cell(), *(Cell(sheet.highest) for sheet in sheets)],
    ]
    averages = []
    for y, (number, name) in enumerate(everyone, start=first):
        own = _range((left, y), (right, y))
        average = _average(name, sheets)
        averages += [] if average is None else [average]
        formula = f'IF(COUNT({own})=0;"";SUM({own})/SUMIF({own};">=0";{possible}))'
        points = [Cell(sheet.scores.get(name)) for sheet in sheets]
        rows.append([Cell(number, CENTER), Cell(name), Cell(average, PERCENT, formula), *points])
    of_all = _range((2, first), (2, last))
    total = Cell(mean(averages) if averages else None, PERCENT, f"AVERAGE({of_all})")
    each = [
        Cell(
            round(mean(sheet.scores.values()), 2) if sheet.scores else None,
            formula=f"ROUND(AVERAGE({_range((left + x, first), (left + x, last))});2)",
        )
        for x, sheet in enumerate(sheets)
    ]
    rows.append([Cell(), Cell("Average", BOLD), total, *each])
    return Sheet("Scores", rows, (0.5, 2.5, 0.9, 1.1), (3, 2))


def _average(name: str, sheets: Iterable[ScoreSheet]) -> float | None:
    """Of what this student has, so a missed quiz does not count as zero."""
    taken = [sheet for sheet in sheets if name in sheet.scores]
    possible = sum(sheet.highest for sheet in taken)
    return sum(sheet.scores[name] for sheet in taken) / possible if possible else None


def say_day(day: str) -> str:
    return f"{date.fromisoformat(day):%b %-d, %Y}"
