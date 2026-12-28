"""Organizer: routines, reminders, the to-do list, classes with their timetable and records, texts,
logins and what it learned.

Everything here can also be filled by voice, apart from what must be spelled right.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import uuid4

from PySide6.QtCore import Qt, QTime, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from voiceassist.actions.by_number import ABSENT, HERE, LATE
from voiceassist.actions.classroom import CLASSES, Classes, ClassList
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import desktop_open
from voiceassist.actions.keyboard import TEXTS, SavedText
from voiceassist.actions.learning import WORDINGS, Habit, Learning, Wording
from voiceassist.actions.library import Library
from voiceassist.actions.logins import LOGINS, Login, forget_password, save_password
from voiceassist.actions.notes import NOTES, Note
from voiceassist.actions.records import (
    SCORES,
    Attendance,
    Records,
    ScoreSheet,
    everyone_in,
    say_day,
)
from voiceassist.actions.reminders import REMINDERS, Reminder, reminder
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.actions.steps import Steps
from voiceassist.actions.timetable import TIMETABLE, Lesson, overlapping, rename
from voiceassist.core.assistant import Outcome
from voiceassist.core.commands import Command, CommandError
from voiceassist.core.dates import find_when, say_time, say_when
from voiceassist.core.text import words
from voiceassist.runtime import own_commands
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Entry, Shelf
from voiceassist.ui.engine import Engine
from voiceassist.ui.widgets import (
    ComboBox,
    FormDialog,
    Page,
    SearchBox,
    button,
    confirm,
    fill,
    label,
    table,
)

_LONGEST_NAME = 60
_LONGEST_PREVIEW = 80
_MOST_RENAMED = 3  # More new names at once are other people.
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_LARGE = 560, 640  # a dialog with a whole class in it
_WEEK_WIDTH = 620  # and one with all days of the week next to each other
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
Fields = dict[str, QWidget | QHBoxLayout]


class EntryDialog(FormDialog):
    """Asks for one thing on a list. `make` turns the fields into it, or raises a ValueError that
    says what is wrong with them."""

    def __init__(
        self, parent: QWidget, title: str, fields: Fields, make: Callable[[], Any], hint: str = ""
    ) -> None:
        super().__init__(parent, title, "Save")
        self.fields = fields
        self._make = make
        self.value: Any = None
        for text, field in fields.items():
            self.form.addRow(text, field)
        if hint:
            self.form.addRow("", label(hint, "muted"))

    def check(self) -> str:
        try:
            self.value = self._make()
        except (ValueError, ActionError) as problem:
            return str(problem)
        return ""


class ListTab(QWidget):
    """Saved things of one kind in a table, with buttons to add, change and remove them."""

    title = ""
    intro = ""  # {name} is what the assistant is called
    nothing = ""  # shown while the list is empty
    add_label = "Add"
    columns: tuple[str, ...] = ()
    widest = 1  # the column that gets the rest of the width
    kind: tuple[str, type] = ("", object)  # the shelf in the database, and what is on it

    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__()
        self.database = database
        self.engine = engine
        self.shelf: Shelf[Any] = Shelf(database, *self.kind)
        self._on_change = on_change
        self._entries: list[Entry[Any]] = []
        self.explanation = label(name="muted")
        self.table = table(list(self.columns), stretch=self.widest)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(lambda: self._edit())
        self.empty = label(self.nothing, "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.problem = label(name="error")
        self.problem.hide()
        self.add = button(self.add_label, self._add, "primary")
        self.edit = button("Edit", self._edit)
        self.remove = button("Remove", self._remove, "danger")
        self.for_chosen = [*self.more_buttons(), self.edit, self.remove]
        row = QHBoxLayout()
        row.addWidget(self.add)
        row.addStretch()
        for widget in self.for_chosen:
            row.addWidget(widget)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 14, 0, 0)
        body.setSpacing(12)
        body.addWidget(self.explanation)
        body.addWidget(self.table, stretch=1)
        body.addWidget(self.empty, stretch=1)
        body.addWidget(self.problem)
        body.addLayout(row)

    # --- What is different for each kind ------------------------------------------------

    def more_buttons(self) -> list[QWidget]:
        """For the chosen row, besides changing and removing it."""
        return []

    def row(self, entry: Entry[Any]) -> list[str]:
        raise NotImplementedError

    def called(self, entry: Entry[Any]) -> str:
        """What the question calls it before it is removed."""
        return f"“{entry.value.name}”"

    def dialog(self, old: Any) -> EntryDialog:
        """Asks for a new one, or for changes to `old`."""
        raise NotImplementedError

    def forget(self, value: Any) -> None:
        """Clean up outside the database after it was removed."""

    def put(self, entry: Entry[Any], value: Any) -> None:
        """Save what has changed about it."""
        self.shelf.put(entry.number, value)

    def entries(self) -> list[Entry[Any]]:
        return self.shelf.all()

    def delete(self, entry: Entry[Any]) -> None:
        self.shelf.remove(entry.number)

    # --- The same for all ----------------------------------------------------------------

    def refresh(self) -> None:
        self.explanation.setText(self.intro.format(name=self.database.get("assistant.name")))
        self.problem.hide()
        self._show()

    def follow(self) -> None:
        """Show what was changed by voice, without losing the chosen row for nothing."""
        if self.entries() != self._entries:
            self._show()

    def chosen(self) -> Entry[Any] | None:
        rows = self.table.selectionModel().selectedRows()
        return self._entries[rows[0].row()] if rows else None

    def changed(self) -> None:
        self.problem.hide()
        self._show()
        self._on_change()

    def explain(self, problem: str) -> None:
        self.problem.setText(problem)
        self.problem.show()

    def new_name(self, field: QLineEdit, old: Any) -> str:
        """What was typed as a name, if it can be said and nothing else is called like that."""
        name = " ".join(field.text().split())
        if not words(name) or "{" in name:
            raise ValueError("Give it a name that you can say.")
        for entry in self.shelf.all():
            if words(entry.value.name) == words(name) and entry.value != old:
                raise ValueError(f"There is already one called “{entry.value.name}”.")
        return name

    def _show(self) -> None:
        self._entries = self.entries()
        fill(self.table, [self.row(entry) for entry in self._entries])
        self.table.setVisible(bool(self._entries))
        self.empty.setVisible(not self._entries)
        self._update_buttons()

    def _update_buttons(self) -> None:
        for widget in self.for_chosen:
            widget.setEnabled(self.chosen() is not None)

    def _add(self, draft: Any = None) -> bool:
        """Returns False if it was not saved."""
        if (value := self._ask(draft)) is None:
            return False
        self.shelf.add(value)
        self.changed()
        return True

    def _edit(self) -> None:
        entry = self.chosen()
        if entry and (value := self._ask(entry.value)) is not None:
            self.put(entry, value)
            self.changed()

    def _ask(self, old: Any) -> Any:
        dialog = self.dialog(old)
        dialog.exec()
        dialog.deleteLater()  # A password should not stay in memory.
        return dialog.value

    def _remove(self) -> None:
        entry = self.chosen()
        if entry and confirm(self, f"Remove {self.called(entry)}?", "Remove"):
            self.delete(entry)
            self.forget(entry.value)
            self.changed()


class RoutinesTab(ListTab):
    title = "Routines"
    intro = "Say its name, such as “{name}, start class”, and all its steps happen in turn."
    nothing = (
        "No routines yet. An example: “Start class” could open file 1, set the volume to 60 "
        "percent and set a timer for 5 minutes."
    )
    add_label = "Add routine"
    columns = "When I say", "Steps"
    kind = ROUTINES, Routine

    def more_buttons(self) -> list[QWidget]:
        return [button("Try it", self._try)]

    def row(self, entry: Entry[Routine]) -> list[str]:
        return [entry.value.name, ", ".join(entry.value.steps)]

    def dialog(self, old: Routine | None) -> EntryDialog:
        checker = Steps(Library(self.database), self._own_commands())
        name = _line(old and old.name, "Start class")
        steps = _lines(
            "\n".join(old.steps) if old else "",
            "open file 1\nset the volume to 60 percent\nset a timer for 5 minutes",
        )
        found = SearchBox("Type a word, such as: timer")
        for item in checker.choices():
            found.addItem(f"{item.say[0]}  ({item.title})", item.say[0])
        found.setCurrentIndex(-1)

        def insert() -> None:
            if step := found.chosen():
                steps.setPlainText("\n".join([*_written(steps), step]))
                found.setCurrentIndex(-1)

        def make() -> Routine:
            called = self.new_name(name, old)
            if checker.is_taken(called):
                raise ValueError(f"“{called}” already does something else. Choose another name.")
            if not _written(steps):
                raise ValueError("Write at least one step.")
            if problem := next(filter(None, map(checker.problem, _written(steps))), ""):
                raise ValueError(problem)
            return Routine(called, _written(steps))

        search = QHBoxLayout()
        search.addWidget(found, stretch=1)
        search.addWidget(button("Add step", insert))
        fields = {"When I say": name, "Do this\n(one step per line)": steps, "Find a step": search}
        hint = "A step is anything that you could say. “Wait 5 seconds” is one too."
        return EntryDialog(self, "Routine", fields, make, hint)

    def put(self, entry: Entry[Routine], value: Routine) -> None:
        super().put(entry, value)
        rename(self.database, "routine", entry.value.name, value.name)

    def begin_with(self, steps: list[str]) -> bool:
        """Ask for a name for these steps. Returns False if it was not saved."""
        return self._add(Routine("", steps))

    @staticmethod
    def _own_commands() -> list[Command]:
        try:
            return own_commands()
        except CommandError:  # The Commands page explains it.
            return []

    def _try(self) -> None:
        if entry := self.chosen():
            self.problem.hide()
            self.engine.submit_text(entry.value.name)
            if not self.engine.is_running:
                self.explain("Start listening on the Home page first.")


class RemindersTab(ListTab):
    title = "Reminders"
    intro = (
        "Say “{name}, remind me at 3 PM to submit the grades”. They only come while this app is "
        "running, but it may be asleep."
    )
    nothing = "No reminders yet."
    add_label = "Add reminder"
    columns = "Number", "What", "When", "Kind"
    kind = REMINDERS, Reminder

    def row(self, entry: Entry[Reminder]) -> list[str]:
        when = say_when(entry.value.when, datetime.now())
        kind = "Alarm" if entry.value.is_alarm else "Reminder"
        return [str(entry.number), entry.value.text, when[0].upper() + when[1:], kind]

    def called(self, entry: Entry[Reminder]) -> str:
        return f"“{entry.value.text}”"

    def dialog(self, old: Reminder | None) -> EntryDialog:
        now = datetime.now()
        text = _line(old and old.text, "submit the grades")
        when = _line(old and say_when(old.when, now), "tomorrow at 3 PM, or every weekday at 7")
        rings = QCheckBox("Ring until I stop it")
        rings.setChecked(bool(old and old.is_alarm))

        def make() -> Reminder:
            if not text.text().strip():
                raise ValueError("What is it about?")
            found, rest = find_when(when.text(), datetime.now())
            if found is None or rest:
                raise ValueError("I don't understand the time. An example: tomorrow at 3 PM.")
            if found.at <= datetime.now():
                raise ValueError("That time is over already.")
            return reminder(text.text().strip(), found, rings.isChecked())

        fields = {"Remind me to": text, "When": when, "": rings}
        return EntryDialog(self, "Reminder", fields, make)


class NotesTab(ListTab):
    title = "To-do list"
    intro = "Say “{name}, note: buy chalk”, “what's on my list?” or “number 2 is done”."
    nothing = "Nothing to do. Enjoy it!"
    add_label = "Add note"
    columns = "Number", "Note", "Done"
    kind = NOTES, Note

    def more_buttons(self) -> list[QWidget]:
        self.done = button("Done", self._switch)
        return [self.done]

    def _update_buttons(self) -> None:
        super()._update_buttons()
        entry = self.chosen()
        self.done.setText("Not done yet" if entry and entry.value.is_done else "Done")

    def row(self, entry: Entry[Note]) -> list[str]:
        return [str(entry.number), entry.value.text, "Done" if entry.value.is_done else ""]

    def called(self, entry: Entry[Note]) -> str:
        return f"“{entry.value.text}”"

    def dialog(self, old: Note | None) -> EntryDialog:
        text = _line(old and old.text, "buy chalk")

        def make() -> Note:
            if not text.text().strip():
                raise ValueError("Write something first.")
            return Note(text.text().strip(), bool(old and old.is_done))

        return EntryDialog(self, "Note", {"Note": text}, make)

    def _switch(self) -> None:
        if entry := self.chosen():
            self.shelf.put(entry.number, replace(entry.value, is_done=not entry.value.is_done))
            row = self.table.currentRow()
            self.changed()
            self.table.selectRow(row)


class ClassesTab(ListTab):
    title = "Classes"
    intro = (
        "Say “{name}, pick a student” or “make 5 groups”. Nobody is picked twice before everyone "
        "had a turn. To change the class, say “use class” and its name."
    )
    nothing = "No class list yet. Add one, with one student per line."
    add_label = "Add class"
    columns = "Class", "Students", "Had a turn", ""
    widest = 0
    kind = CLASSES, ClassList

    def more_buttons(self) -> list[QWidget]:
        return [button("Use this class", self._use)]

    def row(self, entry: Entry[ClassList]) -> list[str]:
        group = entry.value
        turns = len(set(group.had_turn) & set(group.students))
        used = "In use" if Classes(self.database).current() == entry else ""
        return [group.name, str(len(group.students)), str(turns), used]

    def dialog(self, old: ClassList | None) -> EntryDialog:
        name = _line(old and old.name, "7B")
        students = _lines("\n".join(old.students) if old else "", "Ana Cruz\nBen Reyes")

        def make() -> ClassList:
            called, everyone = self.new_name(name, old), _written(students)
            if not everyone:
                raise ValueError("Write at least one student, each on a line of their own.")
            if twice := next((one for one in everyone if everyone.count(one) > 1), ""):
                raise ValueError(f"“{twice}” is there twice. Add an initial to tell them apart.")
            return ClassList(called, everyone, old.had_turn if old else [])

        fields = {"Class": name, "Students\n(one per line)": students}
        hint = "The first one is number 1, and so on. The names stay on this computer."
        return EntryDialog(self, "Class", fields, make, hint)

    def put(self, entry: Entry[ClassList], value: ClassList) -> None:
        """What was saved about the class and its students follows their new names."""
        super().put(entry, value)
        old, records = entry.value, Records(self.database)
        if renamed := _renamed(old.students, value.students):
            names = ", ".join(f"“{before}” is now “{now}”" for before, now in renamed)
            question = f"{names}. Is that the same person, with the same attendance and scores?"
            if confirm(self, question, "Same person", "Somebody else"):
                for before, now in renamed:
                    records.rename_student(old.name, before, now)
        if value.name != old.name:
            records.rename_class(old.name, value.name)
            rename(self.database, "class_name", old.name, value.name)

    def _use(self) -> None:
        if entry := self.chosen():
            Classes(self.database).use(entry.number)
            self.changed()


class TimetableTab(ListTab):
    title = "Timetable"
    intro = (
        "Say “{name}, what is my next class?”. The list of the class that is on is used by itself, "
        "and a routine can be offered when it begins."
    )
    nothing = "No lessons yet. Add each one with its days and its time."
    add_label = "Add lesson"
    columns = "Class", "Days", "Time", "About", "Offers"
    widest = 3
    kind = TIMETABLE, Lesson

    def entries(self) -> list[Entry[Lesson]]:
        return sorted(self.shelf.all(), key=lambda e: (e.value.days[:1], e.value.begins))

    def row(self, entry: Entry[Lesson]) -> list[str]:
        lesson = entry.value
        begins, ends = (_say_clock(at) for at in (lesson.begins, lesson.ends))
        is_gone = lesson.routine and lesson.routine not in self._names(ROUTINES, Routine)
        offers = f"{lesson.routine} (is gone)" if is_gone else lesson.routine
        return [lesson.class_name, _say_days(lesson), f"{begins} to {ends}", lesson.about, offers]

    def called(self, entry: Entry[Lesson]) -> str:
        lesson = entry.value
        return f"{lesson.class_name} on {_say_days(lesson)} at {_say_clock(lesson.begins)}"

    def dialog(self, old: Lesson | None) -> EntryDialog:
        classes = self._names(CLASSES, ClassList)
        name = ComboBox()
        name.setEditable(True)
        name.addItems(classes)
        name.setCurrentText(old.class_name if old else "")
        name.lineEdit().setPlaceholderText("Choose one, or write any name")
        days = [QCheckBox(day) for day in _DAYS]
        row = QHBoxLayout()
        for i, day in enumerate(days):
            day.setChecked(bool(old) and str(i) in old.days)
            day.setMinimumWidth(day.sizeHint().width())
            row.addWidget(day)
        begins, ends = _clock(old.begins if old else "08:00"), _clock(old.ends if old else "09:00")
        about = _line(old and old.about, "Science, room 12")
        routine = ComboBox()
        routine.addItem("Nothing", "")
        for each in self._names(ROUTINES, Routine):
            routine.addItem(each, each)
        routine.choose(old.routine if old else "")

        def make() -> Lesson:
            written = " ".join(name.currentText().split())
            if not words(written):
                raise ValueError("Which class is it?")
            called = next((each for each in classes if words(each) == words(written)), written)
            chosen = "".join(str(i) for i, day in enumerate(days) if day.isChecked())
            if not chosen:
                raise ValueError("Tick at least one day.")
            times = [field.time().toString("HH:mm") for field in (begins, ends)]
            if times[0] >= times[1]:
                raise ValueError("It has to end after it begins.")
            text = " ".join(about.text().split())
            lesson = Lesson(called, chosen, *times, text, routine.currentData())
            others = [entry.value for entry in self.shelf.all() if entry.value != old]
            if other := overlapping(lesson, others):
                raise ValueError(f"{other.class_name} is on at the same time.")
            return lesson

        fields = {
            "Class": name,
            "Days": row,
            "Begins at": begins,
            "Ends at": ends,
            "About (optional)": about,
            "When it begins, offer": routine,
        }
        dialog = EntryDialog(self, "Lesson", fields, make)
        dialog.setMinimumWidth(_WEEK_WIDTH)
        return dialog

    def _names(self, *kind: Any) -> list[str]:
        return [entry.value.name for entry in Shelf(self.database, *kind).all()]


class RecordsTab(ListTab):
    """Attendance and scores. They are entered by voice, so there is nothing to add here."""

    title = "Records"
    intro = (
        "Say “{name}, take attendance” or “{name}, enter scores for quiz 3”. The spreadsheets in "
        "Documents/Class records are only copies, so correct mistakes here."
    )
    nothing = "No attendance and no scores yet."
    columns = "Class", "What", "Day", "Result"
    widest = 3
    kind = SCORES, ScoreSheet

    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__(database, engine, on_change)
        self._records = Records(database)
        self._outdated = ""  # the class whose spreadsheet is not up to date
        self.add.hide()

    def more_buttons(self) -> list[QWidget]:
        return [button("Open spreadsheet", self._open)]

    def entries(self) -> list[Entry[Any]]:
        """The newest first."""
        everything = [*self._records.attendance.all(), *self._records.scores.all()]
        return sorted(everything, key=lambda entry: entry.value.day, reverse=True)

    def row(self, entry: Entry[Attendance | ScoreSheet]) -> list[str]:
        record = entry.value
        if isinstance(record, ScoreSheet):
            count = len(record.scores)
            what = record.name
            result = f"{count} score{'' if count == 1 else 's'}, out of {record.highest:g}"
        else:
            what = "Attendance"
            result = f"{len(record.absent)} absent, {len(record.late)} late"
        return [record.class_name, what, say_day(record.day), result]

    def called(self, entry: Entry[Attendance | ScoreSheet]) -> str:
        record = entry.value
        what = f"“{record.name}”" if isinstance(record, ScoreSheet) else "the attendance"
        return f"{what} of {record.class_name} from {say_day(record.day)}"

    def dialog(self, old: Attendance | ScoreSheet) -> EntryDialog:
        is_scores = isinstance(old, ScoreSheet)
        return self._scores_dialog(old) if is_scores else self._attendance_dialog(old)

    def put(self, entry: Entry[Any], value: Attendance | ScoreSheet) -> None:
        self._shelf_of(value).put(entry.number, value)
        self._outdated = value.class_name

    def delete(self, entry: Entry[Any]) -> None:
        self._shelf_of(entry.value).remove(entry.number)
        self._outdated = entry.value.class_name

    def changed(self) -> None:
        super().changed()
        if (name := self._outdated) and self._write(name) is None and not self._has_records(name):
            self.explain(
                f"The spreadsheet of {name} is still in Documents/Class records. "
                "Delete it there if you don't need it."
            )
        self._outdated = ""

    def _attendance_dialog(self, old: Attendance) -> EntryDialog:
        students = _per_student(old.students, "On this day")
        boxes = []
        for y, name in enumerate(old.students):
            box = ComboBox()
            for status in (HERE, ABSENT, LATE):
                box.addItem(status.capitalize(), status)
            box.choose(ABSENT if name in old.absent else LATE if name in old.late else HERE)
            students.setCellWidget(y, 0, box)
            boxes.append(box)

        def make() -> Attendance:
            now = [box.currentData() for box in boxes]
            absent, late = (
                [name for name, status in zip(old.students, now, strict=True) if status == wanted]
                for wanted in (ABSENT, LATE)
            )
            return replace(old, absent=absent, late=late)

        title = f"Attendance of {old.class_name}, {say_day(old.day)}"
        dialog = EntryDialog(self, title, {"Students": students}, make)
        dialog.resize(*_LARGE)
        return dialog

    def _scores_dialog(self, old: ScoreSheet) -> EntryDialog:
        group = Classes(self.database).named(old.class_name)
        everyone = [name for _, name in everyone_in(group, [old.scores])]
        name, highest = _line(old.name, "Quiz 3"), _line(f"{old.highest:g}", "20")
        students = _per_student(everyone, "Points")
        for y, student in enumerate(everyone):
            points = old.scores.get(student)
            students.setItem(y, 0, QTableWidgetItem("" if points is None else f"{points:g}"))

        def make() -> ScoreSheet:
            called = " ".join(name.text().split())
            if not words(called):
                raise ValueError("Give it a name, such as Quiz 3.")
            other = self._records.score_sheet(old.class_name, called)
            if other and other.value != old:
                raise ValueError(f"There is already one called “{other.value.name}”.")
            if not (most := _number(highest.text())):
                raise ValueError("How many points were possible? An example: 20.")
            scores = {}
            for y, student in enumerate(everyone):
                if not (written := students.item(y, 0).text().strip()):
                    continue
                if (points := _number(written)) is None:
                    raise ValueError(f"The points of {student} must be a number, such as 9.5.")
                scores[student] = points
            return replace(old, name=called, highest=most, scores=scores)

        fields = {"Name": name, "Points possible": highest, "Students": students}
        hint = "Leave it empty for no score. That does not count as zero."
        dialog = EntryDialog(self, f"Scores of {old.class_name}", fields, make, hint)
        dialog.resize(*_LARGE)
        return dialog

    def _shelf_of(self, record: Attendance | ScoreSheet) -> Shelf[Any]:
        is_scores = isinstance(record, ScoreSheet)
        return self._records.scores if is_scores else self._records.attendance

    def _has_records(self, name: str) -> bool:
        return any(entry.value.class_name == name for entry in self.entries())

    def _write(self, name: str) -> str | None:
        """Returns where the spreadsheet is."""
        try:
            return str(self._records.write(Classes(self.database).named(name)))
        except ActionError as problem:
            self.explain(str(problem))
            return None

    def _open(self) -> None:
        if (entry := self.chosen()) and (path := self._write(entry.value.class_name)):
            self.problem.hide()
            try:
                desktop_open(path)
            except ActionError as problem:
                self.explain(str(problem))


class TextsTab(ListTab):
    title = "Texts"
    intro = "Say “{name}, insert my signature”, and it is typed where the cursor is."
    nothing = "No saved texts yet. Add what you often write, such as a signature or an address."
    add_label = "Add text"
    columns = "Name", "Text"
    kind = TEXTS, SavedText

    def row(self, entry: Entry[SavedText]) -> list[str]:
        text = " ".join(entry.value.text.split())
        is_long = len(text) > _LONGEST_PREVIEW
        return [entry.value.name, f"{text[:_LONGEST_PREVIEW]}…" if is_long else text]

    def dialog(self, old: SavedText | None) -> EntryDialog:
        name = _line(old and old.name, "signature")
        text = _lines(old.text if old else "", "Kind regards,\nAna")

        def make() -> SavedText:
            called = self.new_name(name, old)
            if not text.toPlainText().strip():
                raise ValueError("Write the text that should be inserted.")
            return SavedText(called, text.toPlainText())

        return EntryDialog(self, "Saved text", {"Insert my": name, "Text": text}, make)


class LoginsTab(ListTab):
    title = "Logins"
    intro = (
        "Say “{name}, fill in my password”. Only saved voices that may do everything can. "
        "The passwords are in this computer's keyring, never in the files of this app."
    )
    nothing = "No logins yet."
    add_label = "Add login"
    columns = "Name", "User name", "Password"
    kind = LOGINS, Login

    def row(self, entry: Entry[Login]) -> list[str]:
        return [entry.value.name, entry.value.user, "In the keyring"]

    def dialog(self, old: Login | None) -> EntryDialog:
        name, user = _line(old and old.name, "Gmail"), _line(old and old.user, "")
        password = _line("", "Leave it empty to keep the saved one" if old else "")
        password.setEchoMode(QLineEdit.EchoMode.Password)
        title = _line(old and old.title, "Empty if its name is in there")
        key = old.key if old else uuid4().hex

        def make() -> Login:
            called = self.new_name(name, old)
            if not (old or password.text()):
                raise ValueError("Type the password.")
            if password.text():
                save_password(key, password.text())
            return Login(called, user.text().strip(), key, title.text().strip())

        fields = {
            "Name": name,
            "User name": user,
            "Password": password,
            "Words in the window's title": title,
        }
        return EntryDialog(self, "Login", fields, make)

    def forget(self, value: Login) -> None:
        forget_password(value.key)


class LearnedTab(ListTab):
    """What it learned by itself. The first row may be a suggestion, which is on no shelf."""

    title = "Learned"
    intro = (
        "What I learned from your answers and your history. Your own words only work after "
        "“{name}”. Say “{name}, the usual” for what you usually do around this time."
    )
    nothing = (
        "Nothing yet. When I ask “Did you mean…?” and you say “yes” twice to the same words, I "
        "stop asking. When you do the same steps in the same order on 3 days, I suggest a routine."
    )
    columns = "When you say", "It means", ""
    widest = 1
    kind = WORDINGS, Wording
    wants_routine = Signal(object)  # the habit

    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__(database, engine, on_change)
        self.learning = Learning(database)
        # Both can be whole sentences.
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.add.hide()
        self.edit.hide()

    def more_buttons(self) -> list[QWidget]:
        self.make = button("Make routine", self._make_routine, "primary")
        return [self.make]

    def refresh(self) -> None:
        super().refresh()
        if not self.learning.is_on:
            self.explain("Learning is switched off in Settings, so none of this is used.")

    def entries(self) -> list[Entry[Any]]:
        habit = self.learning.suggestion()
        return [*([Entry(0, habit)] if habit else []), *self.shelf.all()]

    def row(self, entry: Entry[Wording | Habit]) -> list[str]:
        learned = entry.value
        if isinstance(learned, Habit):
            return ["A new routine?", ", ".join(learned.phrases), f"On {learned.days} days"]
        state = "Learned" if learned.is_known else "One more “yes” to go"
        return [learned.said, learned.means, state]

    def called(self, entry: Entry[Wording | Habit]) -> str:
        is_habit = isinstance(entry.value, Habit)
        return "this suggestion for good" if is_habit else f"“{entry.value.said}”"

    def delete(self, entry: Entry[Wording | Habit]) -> None:
        if isinstance(entry.value, Habit):
            self.learning.settle(entry.value)
        else:
            super().delete(entry)

    def _update_buttons(self) -> None:
        super()._update_buttons()
        entry = self.chosen()
        self.make.setEnabled(entry is not None and isinstance(entry.value, Habit))

    def _edit(self) -> None:
        """A double click. Only a suggestion can be changed, by making it a routine."""
        self._make_routine()

    def _make_routine(self) -> None:
        entry = self.chosen()
        if entry and isinstance(entry.value, Habit):
            self.wants_routine.emit(entry.value)


class OrganizerPage(Page):
    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__("Organizer")
        self.tabs = QTabWidget()
        self.routines = RoutinesTab(database, engine, on_change)
        self.learned = LearnedTab(database, engine, on_change)
        self.learned.wants_routine.connect(self._make_routine)
        others = (
            RemindersTab,
            NotesTab,
            ClassesTab,
            TimetableTab,
            RecordsTab,
            TextsTab,
            LoginsTab,
        )
        tabs = [self.routines, *(kind(database, engine, on_change) for kind in others)]
        for tab in (*tabs, self.learned):
            self.tabs.addTab(tab, tab.title)
        self.tabs.currentChanged.connect(lambda _: self.refresh())
        self.body.addWidget(self.tabs, stretch=1)
        engine.event.connect(self._follow)

    def refresh(self) -> None:
        self.tabs.currentWidget().refresh()

    def _make_routine(self, habit: Habit) -> None:
        """Its place is among the other routines."""
        self.tabs.setCurrentWidget(self.routines)
        if self.routines.begin_with(list(habit.phrases)):
            self.learned.learning.settle(habit)

    def _follow(self, event: object) -> None:
        if isinstance(event, Outcome) and self.isVisible():
            self.tabs.currentWidget().follow()


def _line(text: str | None, example: str) -> QLineEdit:
    field = QLineEdit(text or "")
    field.setPlaceholderText(example)
    return field


def _lines(text: str, example: str) -> QPlainTextEdit:
    field = QPlainTextEdit(text)
    field.setPlaceholderText(example)
    field.setTabChangesFocus(True)
    return field


def _clock(at: str) -> QTimeEdit:
    """A field for a time such as "08:00"."""
    field = QTimeEdit(QTime.fromString(at, "HH:mm"))
    field.setDisplayFormat("h:mm AP")
    return field


def _per_student(names: Sequence[str], title: str) -> QTableWidget:
    """A table with one field for everyone."""
    result = table([title], stretch=0)
    result.setRowCount(len(names))
    result.setVerticalHeaderLabels(list(names))
    result.verticalHeader().show()
    result.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
    result.setMinimumHeight(200)
    return result


def _say_clock(at: str) -> str:
    return say_time(datetime.strptime(at, "%H:%M"))


def _say_days(lesson: Lesson) -> str:
    return ", ".join(_DAYS[int(day)] for day in lesson.days)


def _number(text: str) -> int | float | None:
    text = text.strip()
    if not _NUMBER.fullmatch(text):
        return None
    return int(text) if text.isdecimal() else float(text.replace(",", "."))


def _renamed(old: Sequence[str], new: Sequence[str]) -> list[tuple[str, str]]:
    """Who stands at the same place with another name, which may only be spelled right now."""
    if len(old) != len(new):
        return []
    pairs = zip(old, new, strict=True)
    changed = [(a, b) for a, b in pairs if a != b and a not in new and b not in old]
    return changed if len(changed) <= _MOST_RENAMED else []


def _written(field: QPlainTextEdit) -> list[str]:
    """The lines that have something on them."""
    return [line.strip() for line in field.toPlainText().splitlines() if line.strip()]
