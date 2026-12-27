"""Apps: which ones may be opened, and what they open with."""

import os
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLineEdit, QTableWidgetItem, QWidget

from voiceassist.actions.apps import OWN_APPS, OwnApp, installed_apps, own_number
from voiceassist.actions.library import Item, Library
from voiceassist.core.commands import Command
from voiceassist.core.text import words
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf
from voiceassist.ui.engine import Engine
from voiceassist.ui.widgets import (
    FormDialog,
    Page,
    PathField,
    SearchBox,
    button,
    choose_files,
    choose_folder,
    confirm,
    label,
    table,
)

_LONGEST_NAME = 60


class OwnAppDialog(FormDialog):
    """A program that is not in the menu, or an app with a file or folder to open."""

    def __init__(self, parent: QWidget, own: OwnApp | None = None) -> None:
        super().__init__(parent, "Edit app" if own else "Add app or project", "Save")
        self.name = QLineEdit(own.name if own else "")
        self.name.setMaxLength(_LONGEST_NAME)
        self.name.setPlaceholderText("my project")
        self.app = SearchBox("Type a part of its name, such as: code")
        menu = installed_apps()
        for app in sorted(menu.values(), key=lambda app: app.name.casefold()):
            if app.works and not app.shortcut:
                self.app.addItem(app.name, app.id)
        self.program = PathField(("Choose…", lambda: _one(choose_files(self, "Program"))))
        self.opens = PathField(
            ("File…", lambda: _one(choose_files(self, "Open this file"))),
            ("Folder…", lambda: choose_folder(self, "Open this folder")),
        )
        self.opens.edit.setPlaceholderText("Leave empty to open only the app")
        self.app.setCurrentIndex(-1)
        if own and own.program in menu:
            self.app.choose(own.program)
        elif own:
            self.program.edit.setText(own.program)
        if own:
            self.opens.edit.setText(own.opens)
        self.form.addRow("When I say “open …”", self.name)
        self.form.addRow("App", self.app)
        self.form.addRow("or another program", self.program)
        self.form.addRow("Open with it", self.opens)

    def check(self) -> str:
        own = self.result_()
        if not words(own.name):
            return "What do you want to say after “open”? For example: my project."
        if self.app.currentText().strip() and not self.app.chosen():
            return "Choose an app from the list, or leave it empty."
        if self.app.chosen() and self.program.text():
            return "Choose either an app or another program, not both."
        if not own.program:
            return "Choose an app or a program."
        if not self.app.chosen() and not is_program(own.program):
            return "That is not a program. Choose the file that starts it."
        if own.opens and not Path(own.opens).exists():
            return "That file or folder does not exist."
        return ""

    def result_(self) -> OwnApp:
        name = self.name.text().strip().removeprefix("open ").strip()
        return OwnApp(name, self.app.chosen() or self.program.text(), self.opens.text())


class AppsPage(Page):
    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__("Apps")
        self._database = database
        self._engine = engine
        self._on_change = on_change
        self._shelf = Shelf(database, OWN_APPS, OwnApp)
        self._items: list[Item] = []
        self.library: Library = None  # type: ignore[assignment]  # refresh() makes it
        self.intro = label(name="muted")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search, for example: code, browser, settings")
        self.search.setAccessibleName("Search the apps")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._show_found)
        self.table = table(["App", "When I say", "Opens"], stretch=1)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._switch)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(lambda: self._edit())
        self.empty = label(name="muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.problem = label(name="error")
        self.problem.hide()
        self.try_ = button("Try it", self._try)
        self.edit = button("Edit", self._edit)
        self.remove = button("Remove", self._remove, "danger")
        row = QHBoxLayout()
        row.addWidget(button("Add app or project", self._add, "primary"))
        row.addStretch()
        for widget in (self.try_, self.edit, self.remove):
            row.addWidget(widget)
        self.body.addWidget(self.intro)
        self.body.addWidget(self.search)
        self.body.addWidget(self.table, stretch=1)
        self.body.addWidget(self.empty, stretch=1)
        self.body.addWidget(self.problem)
        self.body.addLayout(row)
        engine.trouble.connect(self._explain)

    def refresh(self) -> None:
        self.library = Library(self._database)
        name = self._database.get("assistant.name")
        self.intro.setText(
            f"Tick what {name} may open, then say for example “{name}, open calculator”, and later "
            f"“{name}, close calculator”. You can also switch to it, minimize or maximize it. Only "
            "apps that work on this computer are listed. Add your own to open an app with a file "
            "or folder, such as VS Code with your project."
        )
        self.problem.hide()
        self._show_found()

    def _show_found(self) -> None:
        text = self.search.text().strip()
        self._items = [item for item in self.library.search(text) if item.is_app]
        own = {entry.number: entry.value for entry in self._shelf.all()}
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            number = own_number(item.target)
            opens = own[number].opens if number in own else ""
            cells = (item.title.removeprefix("Open "), " | ".join(item.say), Path(opens).name)
            for column, cell in enumerate(cells):
                self.table.setItem(row, column, _cell(cell, opens if column == 2 else cell))
            first = self.table.item(row, 0)
            first.setFlags(first.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            is_on = self.library.is_on(item)
            first.setCheckState(Qt.CheckState.Checked if is_on else Qt.CheckState.Unchecked)
        self.table.blockSignals(False)
        self.table.setVisible(bool(self._items))
        self.empty.setVisible(not self._items)
        self.empty.setText(f"No app found for “{text}”. If it isn't in the menu, add it below.")
        self._update_buttons()

    def _switch(self, cell: QTableWidgetItem) -> None:
        if cell.column() == 0:
            is_on = cell.checkState() is Qt.CheckState.Checked
            self.library.switch(self._items[cell.row()], is_on)
            self._update_buttons()
            self._on_change()

    def _chosen(self) -> Item | None:
        rows = self.table.selectionModel().selectedRows()
        return self._items[rows[0].row()] if rows else None

    def _update_buttons(self) -> None:
        item = self._chosen()
        is_own = item is not None and own_number(item.target) is not None
        self.try_.setEnabled(item is not None and self.library.is_on(item))
        self.edit.setEnabled(is_own)
        self.remove.setEnabled(is_own)

    def _try(self) -> None:
        if item := self._chosen():
            self.problem.hide()
            self._engine.carry_out(Command([], item.action, item.target))

    def _add(self) -> None:
        dialog = OwnAppDialog(self)
        if dialog.exec():
            self._shelf.add(dialog.result_())
            self._changed()

    def _edit(self) -> None:
        item = self._chosen()
        number = own_number(item.target) if item else None
        if number is None:
            return
        dialog = OwnAppDialog(self, self._shelf.get(number))
        if dialog.exec():
            self._shelf.put(number, dialog.result_())
            self._changed()

    def _remove(self) -> None:
        item = self._chosen()
        number = own_number(item.target) if item else None
        if number is None:
            return
        name = item.title.removeprefix("Open ")
        if confirm(self, f"Remove “{name}” from this list? Nothing is uninstalled.", "Remove"):
            self._shelf.remove(number)
            self._changed()

    def _changed(self) -> None:
        self.refresh()
        self._on_change()

    def _explain(self, problem: str) -> None:
        self.problem.setText(problem)
        self.problem.show()


def is_program(path: str) -> bool:
    return Path(path).is_absolute() and Path(path).is_file() and os.access(path, os.X_OK)


def _one(paths: list[str]) -> str:
    return paths[0] if paths else ""


def _cell(text: str, tip: str) -> QTableWidgetItem:
    cell = QTableWidgetItem(text)
    cell.setToolTip(tip)
    return cell
