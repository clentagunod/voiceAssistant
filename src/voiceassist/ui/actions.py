"""Actions: a searchable list of everything it can do besides the user's own commands."""

import shutil
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLineEdit, QTableView

from voiceassist.actions.library import Item, Library
from voiceassist.core.commands import Command
from voiceassist.core.numbers import TEXT
from voiceassist.storage.database import Database
from voiceassist.ui.widgets import ComboBox, Page, button, label, style_table

_HEADERS = ("What it does", "When I say", "Works")
_WORKS_WIDTH = 180  # the other two columns share the rest
_ROW_HEIGHT = 38
_TICKED = "ticked"
_NO_PARENT = QModelIndex()


class FoundActions(QAbstractTableModel):
    """The actions on screen. A table with this many ordinary cells would be slow to fill."""

    def __init__(self, page: "ActionsPage") -> None:
        super().__init__(page)
        self._page = page
        self.items: list[Item] = []

    def show(self, items: list[Item]) -> None:
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = _NO_PARENT) -> int:  # noqa: N802 - Qt's name
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent: QModelIndex = _NO_PARENT) -> int:  # noqa: N802 - Qt's name
        return 0 if parent.isValid() else len(_HEADERS)

    def headerData(  # noqa: N802 - Qt's name
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if orientation is Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return _HEADERS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        item, column = self.items[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return (item.title, " | ".join(item.say), self._page.works(item))[column]
        if role == Qt.ItemDataRole.ToolTipRole:
            return (item.group, "\n".join(item.say), self._page.works(item))[column]
        if role == Qt.ItemDataRole.CheckStateRole and column == 0:
            is_on = self._page.library.is_on(item)
            return Qt.CheckState.Checked if is_on else Qt.CheckState.Unchecked
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        flags = super().flags(index)
        return flags if index.column() else flags | Qt.ItemFlag.ItemIsUserCheckable

    def setData(  # noqa: N802 - Qt's name
        self, index: QModelIndex, value: Any, role: int = Qt.ItemDataRole.EditRole
    ) -> bool:
        if role != Qt.ItemDataRole.CheckStateRole:
            return False
        is_on = Qt.CheckState(value) is Qt.CheckState.Checked
        self._page.switch(self.items[index.row()], is_on)
        self.dataChanged.emit(index, index.siblingAtColumn(len(_HEADERS) - 1))
        return True


class ActionsPage(Page):
    def __init__(
        self,
        database: Database,
        on_change: Callable[[], None],
        add_command: Callable[[Command], bool],
    ) -> None:
        super().__init__("Actions")
        self._database = database
        self._on_change = on_change
        self._add_command = add_command
        self.library: Library = None  # type: ignore[assignment]  # refresh() makes it
        self.intro = label(name="muted")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search, for example: timer, heart, print")
        self.search.setAccessibleName("Search the actions")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._show_found)
        self.group = ComboBox()
        self.group.setAccessibleName("Show only this group")
        self.group.currentIndexChanged.connect(self._show_found)
        filters = QHBoxLayout()
        filters.addWidget(self.search, stretch=1)
        filters.addWidget(self.group)

        self.found = FoundActions(self)
        self.table = QTableView()
        self.table.setModel(self.found)
        style_table(self.table)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(_ROW_HEIGHT)
        for column in (0, 1):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.Stretch
            )
        self.table.setColumnWidth(2, _WORKS_WIDTH)
        self.table.selectionModel().selectionChanged.connect(self._update_button)
        self.empty = label(name="muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.add = button("Say it my way", self._add)
        self.add.setToolTip("Add your own phrase for this action")
        self.message = label(name="muted")
        bottom = QHBoxLayout()
        bottom.addWidget(self.add)
        bottom.addWidget(self.message, stretch=1)

        self.body.addWidget(self.intro)
        self.body.addLayout(filters)
        self.body.addWidget(self.table, stretch=1)
        self.body.addWidget(self.empty, stretch=1)
        self.body.addLayout(bottom)

    def refresh(self) -> None:
        self.library = Library(self._database)
        settings = self._database.all_settings()
        self._name = settings["assistant.name"]
        self._mode = settings["assistant.mode"]
        self._voices_only = settings["recognition.mode"] == "voice"
        self._can_type = settings["window.talk_bar"]
        self._is_name_needed = self._mode == "name" and not self._voices_only
        self.intro.setText(self._explain())

        chosen = self.group.currentData() or ""
        self.group.blockSignals(True)
        self.group.clear()
        self.group.addItem("All groups", "")
        self.group.addItem("Ticked", _TICKED)
        self._all = [item for item in self.library.items if not item.is_app]
        for group in dict.fromkeys(item.group for item in self._all):
            self.group.addItem(group, group)
        self.group.setCurrentIndex(max(0, self.group.findData(chosen)))
        self.group.blockSignals(False)
        self._show_found()

    def works(self, item: Item) -> str:
        """When it works, with the settings as they are now."""
        is_on = self.library.is_on(item)
        if self._mode == "button":
            text = "After Talk"
        elif is_on and not self._is_name_needed and TEXT not in item.phrases[0]:
            text = "Just say it"
        else:
            text = f"After “{self._name}”"
        if item.needs_trust and not self._voices_only:
            return "Only typed" if self._can_type else "With Voice Recognition"
        return f"{text}, asks first" if item.asks_first else text

    def switch(self, item: Item, on: bool) -> None:
        self.library.switch(item, on)
        self._on_change()

    def _explain(self) -> str:
        first = {
            "button": "Press Talk and then say any of these.",
            "always": f"Ticked ones work right away. For the others, say “{self._name}” first.",
            "name": f"Say “{self._name}” and then any of these. Ticked ones also work without "
            f"“{self._name}” while Voice Recognition is on.",
        }[self._mode]
        missing = "" if shutil.which("soffice") else " LibreOffice isn't installed."
        return f"{first}{missing}"

    def _show_found(self) -> None:
        text, group = self.search.text().strip(), self.group.currentData()
        items = [item for item in self.library.search(text) if not item.is_app]
        if group == _TICKED:
            items = [item for item in items if self.library.is_on(item)]
        elif group:
            items = [item for item in items if item.group == group]
        self.found.show(items)
        self.table.setVisible(bool(items))
        self.empty.setVisible(not items)
        self.empty.setText(
            f"Nothing found for “{text}”. Try another word or another group."
            if text
            else "Nothing is ticked yet."
        )
        self.message.setText(f"{len(items)} of {len(self._all)} actions")
        self._update_button()

    def _chosen(self) -> Item | None:
        rows = self.table.selectionModel().selectedRows()
        return self.found.items[rows[0].row()] if rows else None

    def _update_button(self) -> None:
        self.add.setEnabled(self._chosen() is not None)

    def _add(self) -> None:
        item = self._chosen()
        if item and self._add_command(item.command(item.phrases)):
            self.message.setText("Added. You can change it on the Commands page.")
