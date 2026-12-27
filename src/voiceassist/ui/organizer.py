"""Organizer: routines, reminders, the to-do list, classes, saved texts and logins.

Everything here can also be filled by voice, apart from what must be spelled right.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from voiceassist.actions.classroom import CLASSES, CURRENT_CLASS, ClassList
from voiceassist.actions.errors import ActionError
from voiceassist.actions.keyboard import TEXTS, SavedText
from voiceassist.actions.library import Library
from voiceassist.actions.logins import LOGINS, Login, forget_password, save_password
from voiceassist.actions.notes import NOTES, Note
from voiceassist.actions.reminders import REMINDERS, Reminder, reminder
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.actions.steps import Steps
from voiceassist.core.assistant import Outcome
from voiceassist.core.commands import Command, CommandError
from voiceassist.core.dates import find_when, say_when
from voiceassist.core.text import words
from voiceassist.runtime import own_commands
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Entry, Shelf
from voiceassist.ui.engine import Engine
from voiceassist.ui.widgets import (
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

    # --- The same for all ----------------------------------------------------------------

    def refresh(self) -> None:
        self.explanation.setText(self.intro.format(name=self.database.get("assistant.name")))
        self.problem.hide()
        self._show()

    def follow(self) -> None:
        """Show what was changed by voice, without losing the chosen row for nothing."""
        if self.shelf.all() != self._entries:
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
        self._entries = self.shelf.all()
        fill(self.table, [self.row(entry) for entry in self._entries])
        self.table.setVisible(bool(self._entries))
        self.empty.setVisible(not self._entries)
        self._update_buttons()

    def _update_buttons(self) -> None:
        for widget in self.for_chosen:
            widget.setEnabled(self.chosen() is not None)

    def _add(self) -> None:
        if (value := self._ask(None)) is not None:
            self.shelf.add(value)
            self.changed()

    def _edit(self) -> None:
        entry = self.chosen()
        if entry and (value := self._ask(entry.value)) is not None:
            self.shelf.put(entry.number, value)
            self.changed()

    def _ask(self, old: Any) -> Any:
        dialog = self.dialog(old)
        dialog.exec()
        dialog.deleteLater()  # A password should not stay in memory.
        return dialog.value

    def _remove(self) -> None:
        entry = self.chosen()
        if entry and confirm(self, f"Remove {self.called(entry)}?", "Remove"):
            self.shelf.remove(entry.number)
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
        numbers, chosen = [e.number for e in self._entries], self.database.get(CURRENT_CLASS)
        is_used = entry.number == (chosen if chosen in numbers else numbers[0])
        used = "In use" if is_used else ""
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
        return EntryDialog(self, "Class", fields, make, "The names stay on this computer.")

    def _use(self) -> None:
        if entry := self.chosen():
            self.database.set(CURRENT_CLASS, entry.number)
            self.changed()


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
        "Say “{name}, fill in my password”. Only saved voices may, or you with the Talk button. "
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


class OrganizerPage(Page):
    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__("Organizer")
        self.tabs = QTabWidget()
        for kind in (RoutinesTab, RemindersTab, NotesTab, ClassesTab, TextsTab, LoginsTab):
            tab = kind(database, engine, on_change)
            self.tabs.addTab(tab, tab.title)
        self.tabs.currentChanged.connect(lambda _: self.refresh())
        self.body.addWidget(self.tabs, stretch=1)
        engine.event.connect(self._follow)

    def refresh(self) -> None:
        self.tabs.currentWidget().refresh()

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


def _written(field: QPlainTextEdit) -> list[str]:
    """The lines that have something on them."""
    return [line.strip() for line in field.toPlainText().splitlines() if line.strip()]
