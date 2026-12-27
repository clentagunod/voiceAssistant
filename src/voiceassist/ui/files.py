"""Files: everything that opens by its number. This is the only place that shows the names."""

from collections.abc import Callable
from datetime import datetime

from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from voiceassist.actions.apps import App, installed_apps
from voiceassist.actions.files import FILES, KIND_OF, OTHER, TO_EDIT, NumberedFile, is_url
from voiceassist.actions.finder import FOUND
from voiceassist.core.assistant import Outcome
from voiceassist.core.commands import Command
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Entry, Shelf
from voiceassist.ui.engine import Engine
from voiceassist.ui.widgets import (
    FormDialog,
    Page,
    SearchBox,
    button,
    choose_files,
    choose_folder,
    confirm,
    fill,
    label,
    table,
)

_AS_USUAL = "As usual"
_EDIT_IT = "For editing, not as a slideshow"
_HIGHEST = 9999
_HIDDEN = "•" * 12
_FOUND_HEIGHT = 80, 170  # at least and at most


class FileDialog(FormDialog):
    """Change the number of a file and what opens it."""

    def __init__(self, parent: QWidget, entry: Entry[NumberedFile], apps: dict[str, App]) -> None:
        super().__init__(parent, f"File {entry.number}", "Save")
        file = entry.value
        self.number = QSpinBox()
        self.number.setRange(1, _HIGHEST)
        self.number.setValue(entry.number)
        self.opens = SearchBox()
        self.opens.addItem(_AS_USUAL, "")
        if file.kind == "presentation":
            self.opens.addItem(_EDIT_IT, TO_EDIT)
        for app in _by_name(apps):
            self.opens.addItem(app.name, app.id)
        self.opens.choose(file.opens)
        self.form.addRow("Number", self.number)
        self.form.addRow("Open it", self.opens)
        self.form.addRow("", label("If the number is taken, the two files swap.", "muted"))
        self._kind = file.kind

    def check(self) -> str:
        if not self.opens.chosen() and self.opens.currentText() != _AS_USUAL:
            return "Choose an app from the list."
        if self._kind == OTHER and not self.opens.chosen():
            return "This kind of file needs an app. Choose one from the list."
        return ""


class FilesPage(Page):
    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__("Files")
        self._database = database
        self._engine = engine
        self._on_change = on_change
        self._shelf = Shelf(database, FILES, NumberedFile)
        self._entries: list[Entry[NumberedFile]] = []
        self._finds: list[Entry[NumberedFile]] = []
        self._apps: dict[str, App] = {}
        self.intro = label(name="muted")
        self.hide_names = QCheckBox("Hide the names, for example while others see this screen")
        self.hide_names.toggled.connect(self._switch_names)
        self.table = table(["Number", "Name", "Kind", "Opens with"], stretch=1)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(lambda: self._edit())
        self.empty = label(
            "No files yet. Add a presentation, a document, a folder or a website, and it gets "
            "a number.",
            "muted",
        )
        self.problem = label(name="error")
        self.problem.hide()
        self.edit = button("Edit", self._edit)
        self.open = button("Open", self._open)
        self.remove = button("Remove", self._remove, "danger")
        row = QHBoxLayout()
        row.addWidget(button("Add files", self._add_files, "primary"))
        row.addWidget(button("Add folder", self._add_folder))
        row.addWidget(button("Add website", self._add_site))
        row.addStretch()
        for widget in (self.edit, self.open, self.remove):
            row.addWidget(widget)
        for widget in (self.intro, self.hide_names):
            self.body.addWidget(widget)
        self.body.addWidget(self.table, stretch=1)
        self.body.addWidget(self.empty, stretch=1)
        self.body.addWidget(self.problem)
        self.body.addLayout(row)
        self.found = FoundFiles(self, database, engine)
        self.body.addWidget(self.found)
        engine.trouble.connect(self._explain)
        engine.event.connect(self._follow)

    def refresh(self) -> None:
        name = self._database.get("assistant.name")
        self.intro.setText(
            f"Say “{name}, open file number 1”, and later “{name}, close file number 1”. While it "
            "is open, you can also switch to it, minimize, maximize or save it. "
            f"{name} only says and saves the numbers. The names stay on this page. It can also "
            f"find files in the folders that you add: “{name}, find my pictures from last week”."
        )
        self._apps = installed_apps()
        self.problem.hide()
        self.hide_names.blockSignals(True)
        self.hide_names.setChecked(self._database.get("window.hide_files"))
        self.hide_names.blockSignals(False)
        self._show_files()

    def _show_files(self) -> None:
        self._entries = self._shelf.all()
        self.found.show_files(self.hide_names.isChecked())
        fill(self.table, [self._row(entry) for entry in self._entries])
        if self.hide_names.isChecked():
            for row in range(len(self._entries)):
                self.table.item(row, 1).setToolTip("")
        else:
            for row, entry in enumerate(self._entries):
                self.table.item(row, 1).setToolTip(entry.value.place)
        self.table.setVisible(bool(self._entries))
        self.empty.setVisible(not self._entries)
        self._update_buttons()

    def _row(self, entry: Entry[NumberedFile]) -> list[str]:
        file = entry.value
        name = file.place if is_url(file.place) else file.path.name or file.place
        if self.hide_names.isChecked():
            name = _HIDDEN
        kind = file.kind[0].upper() + file.kind[1:]
        if file.opens == TO_EDIT:
            opens = _EDIT_IT
        elif file.opens:
            app = self._apps.get(file.opens)
            opens = app.name if app else f"{file.opens} (not installed)"
        elif file.kind == OTHER:
            opens = "Needs an app"
        else:
            opens = "Slideshow" if file.kind == "presentation" else _AS_USUAL
        return [str(entry.number), name, kind if file.is_there else "Not found", opens]

    def _follow(self, event: object) -> None:
        """Show what was found or added by voice."""
        if isinstance(event, Outcome) and self.isVisible():
            self.found.show_files(self.hide_names.isChecked())
            if self._shelf.all() != self._entries:
                self._show_files()

    def add(self, places: list[str]) -> None:
        """Give each of these paths or addresses the next free number."""
        known = {entry.value.place for entry in self._shelf.all()}
        for place in places:
            if place not in known:
                self._shelf.add(NumberedFile(place))
        self._changed()
        needs_app = [e.number for e in self._entries if self._needs_app(e.value)]
        if needs_app:
            self._explain(f"Choose an app for file {needs_app[0]} with “Edit” before you use it.")

    @staticmethod
    def _needs_app(file: NumberedFile) -> bool:
        return file.is_there and file.kind == OTHER and not file.opens

    def _add_files(self) -> None:
        kinds = " ".join(f"*{suffix}" for suffix in KIND_OF)
        self.add(choose_files(self, "Add files", f"Documents, pictures, sound and video ({kinds})"))

    def _add_folder(self) -> None:
        if folder := choose_folder(self, "Add folder"):
            self.add([folder])

    def _add_site(self) -> None:
        url, accepted = QInputDialog.getText(
            self, "Add website", "Web address:", QLineEdit.EchoMode.Normal, "https://"
        )
        if not accepted:
            return
        if is_url(url.strip()):
            self.add([url.strip()])
        else:
            self._explain("A web address must start with http:// or https://")

    def _chosen(self) -> Entry[NumberedFile] | None:
        rows = self.table.selectionModel().selectedRows()
        return self._entries[rows[0].row()] if rows else None

    def _update_buttons(self) -> None:
        for widget in (self.edit, self.open, self.remove):
            widget.setEnabled(self._chosen() is not None)

    def _edit(self) -> None:
        entry = self._chosen()
        if entry is None:
            return
        dialog = FileDialog(self, entry, self._apps)
        if not dialog.exec():
            return
        number = dialog.number.value()
        other = self._shelf.get(number)
        self._shelf.put(number, NumberedFile(entry.value.place, dialog.opens.chosen()))
        if number != entry.number:
            if other:
                self._shelf.put(entry.number, other)
            else:
                self._shelf.remove(entry.number)
        self._changed()

    def _open(self) -> None:
        """Try it, the same way as the assistant does."""
        if entry := self._chosen():
            self.problem.hide()
            self._engine.carry_out(Command([], "file.open", str(entry.number)))

    def _remove(self) -> None:
        entry = self._chosen()
        if entry is None:
            return
        question = f"Remove file {entry.number} from this list? The file itself stays."
        if confirm(self, question, "Remove"):
            self._shelf.remove(entry.number)
            self._changed()

    def _switch_names(self, are_hidden: bool) -> None:
        self._database.set("window.hide_files", are_hidden)
        self._show_files()

    def _changed(self) -> None:
        self.problem.hide()
        self._show_files()
        self._on_change()

    def _explain(self, problem: str) -> None:
        self.problem.setText(problem)
        self.problem.show()


class FoundFiles(QWidget):
    """What the last search found. It is only there if there is something to see."""

    def __init__(self, page: FilesPage, database: Database, engine: Engine) -> None:
        super().__init__()
        self._page = page
        self._engine = engine
        self._shelf = Shelf(database, FOUND, NumberedFile)
        self._entries: list[Entry[NumberedFile]] | None = None
        self._are_names_hidden = False
        self.table = table(["Result", "Name", "Kind", "Changed"], stretch=1)
        self.table.setMinimumHeight(_FOUND_HEIGHT[0])
        self.table.setMaximumHeight(_FOUND_HEIGHT[1])
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.doubleClicked.connect(lambda: self._open())
        self.open = button("Open", self._open)
        self.keep = button("Give it a number", self._keep)
        row = QHBoxLayout()
        hint = label("Say “open result 1”, or “keep result 1” to give it a number.", "muted")
        row.addWidget(hint, stretch=1)
        for widget in (self.open, self.keep, button("Clear", self._clear)):
            row.addWidget(widget)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.addWidget(label("Found files", "section"))
        body.addWidget(self.table)
        body.addLayout(row)

    def show_files(self, are_names_hidden: bool) -> None:
        entries = self._shelf.all()
        if (entries, are_names_hidden) == (self._entries, self._are_names_hidden):
            return
        self._entries, self._are_names_hidden = entries, are_names_hidden
        fill(self.table, [self._row(entry) for entry in entries])
        self.setVisible(bool(entries))
        self._update_buttons()

    def _row(self, entry: Entry[NumberedFile]) -> list[str]:
        path, kind = entry.value.path, entry.value.kind
        name = _HIDDEN if self._are_names_hidden else path.name
        try:
            changed = f"{datetime.fromtimestamp(path.stat().st_mtime):%b %-d, %Y}"
        except OSError:
            changed = "Not found"
        return [str(entry.number), name, kind[0].upper() + kind[1:], changed]

    def _chosen(self) -> Entry[NumberedFile] | None:
        rows = self.table.selectionModel().selectedRows()
        return self._entries[rows[0].row()] if rows and self._entries else None

    def _update_buttons(self) -> None:
        for widget in (self.open, self.keep):
            widget.setEnabled(self._chosen() is not None)

    def _open(self) -> None:
        if entry := self._chosen():
            command = Command([], "computer.run", "found open {number}")
            self._engine.carry_out(command, entry.number)

    def _keep(self) -> None:
        if entry := self._chosen():
            self._page.add([entry.value.place])

    def _clear(self) -> None:
        self._shelf.clear()
        self.show_files(self._are_names_hidden)


def _by_name(apps: dict[str, App]) -> list[App]:
    here = (app for app in apps.values() if not app.shortcut and app.works)
    return sorted(here, key=lambda app: app.name.casefold())
