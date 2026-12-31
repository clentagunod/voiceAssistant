"""Commands: the user's own phrases, and what each of them does."""

from collections.abc import Callable

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
)

from voiceassist.actions.apps import installed_apps
from voiceassist.actions.catalog import ACTIONS, TargetKind
from voiceassist.actions.computer_list import computer_commands
from voiceassist.actions.library import Library
from voiceassist.actions.office import office_commands
from voiceassist.core.commands import (
    Command,
    CommandError,
    load_commands,
    parse_commands,
    save_commands,
)
from voiceassist.paths import commands_path
from voiceassist.storage.database import Database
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

_SEARCHED = (TargetKind.APP, TargetKind.COMPUTER, TargetKind.OFFICE)
_AMOUNTS = {
    TargetKind.NUMBER: "5, or write {number} in each phrase",
    TargetKind.DURATION: "5 minutes, or write {duration} in each phrase",
}


class CommandDialog(FormDialog):
    """Add or edit one command. Stays open with an explanation until it is valid."""

    def __init__(
        self, parent, commands: list[Command], index: int | None, draft: Command | None = None
    ) -> None:
        super().__init__(parent, "Add command" if index is None else "Edit command", "Save command")
        self._commands = commands
        self._index = index
        current = commands[index] if index is not None else draft
        self.phrases = QPlainTextEdit("\n".join(current.phrases) if current else "")
        self.phrases.setPlaceholderText("next slide\nnext slide please")
        self.phrases.setTabChangesFocus(True)
        self.action = QComboBox()
        for key, info in ACTIONS.items():
            self.action.addItem(info.label, key)
        self.target = SearchBox()
        self.amount = QLineEdit()
        self.reply = QTextEdit()
        self.reply.setAcceptRichText(False)
        self.reply.setPlainText("\n".join(current.replies) if current else "")
        self.reply.setTabChangesFocus(True)
        self.reply.setAccessibleName("Replies, one per line")
        self.reply.setPlaceholderText("Leave empty for the usual reply")
        self.reply.setMaximumHeight(120)
        self.form.addRow("When I say\n(one per line)", self.phrases)
        self.form.addRow("Do this", self.action)
        self.form.addRow("With", self.target)
        self.form.addRow("With", self.amount)
        self.form.addRow("Then reply\n(one per line)", self.reply)
        self.form.addRow(
            label("Picks one at random. Qwen replies can override these in Settings.", "muted")
        )

        if current:
            self.action.setCurrentIndex(self.action.findData(current.action))
        self.action.currentIndexChanged.connect(self._show_targets)
        self._show_targets()
        if current and current.target:
            self.amount.setText(current.target)
            self.target.choose(current.target)  # Also one that is not installed here.

    def _show_targets(self) -> None:
        kind = ACTIONS[self.action.currentData()].target
        self.target.clear()
        for text, value in _choices(kind):
            self.target.addItem(text, value)
        self.target.setCurrentIndex(-1)
        self.form.setRowVisible(self.target, kind in _SEARCHED)
        self.form.setRowVisible(self.amount, kind in _AMOUNTS)
        self.amount.setPlaceholderText(_AMOUNTS.get(kind, ""))
        self.explain("")

    def _chosen_target(self) -> str:
        kind = ACTIONS[self.action.currentData()].target
        if kind in _AMOUNTS:
            return self.amount.text().strip()
        return self.target.chosen() if kind in _SEARCHED else ""

    def check(self) -> str:
        action, target = self.action.currentData(), self._chosen_target()
        if not target and ACTIONS[action].target in _SEARCHED:
            return "Choose one from the list next to “With”."
        replies = list(
            dict.fromkeys(
                line.strip() for line in self.reply.toPlainText().splitlines() if line.strip()
            )
        )
        command = Command(
            [line.strip() for line in self.phrases.toPlainText().splitlines() if line.strip()],
            action,
            target,
            replies[0] if replies else "",
            tuple(replies[1:]),
        )
        commands = list(self._commands)
        if self._index is None:
            commands.append(command)
        else:
            commands[self._index] = command
        try:
            parse_commands({"commands": [c.to_dict() for c in commands]})
        except CommandError as error:
            return str(error)
        self._commands[:] = commands
        return ""


def _choices(kind: TargetKind) -> list[tuple[str, str]]:
    """What an action can be used with: a text to read and the value to save."""
    if kind is TargetKind.OFFICE:
        return [(command.label, key) for key, command in office_commands().items()]
    if kind is TargetKind.COMPUTER:
        return [(command.label, key) for key, command in computer_commands().items()]
    if kind is TargetKind.APP:
        apps = installed_apps().values()
        return sorted((app.title.removeprefix("Open "), app.id) for app in apps)
    return []


class CommandsPage(Page):
    def __init__(self, database: Database, on_change: Callable[[], None]) -> None:
        super().__init__("Commands")
        self._database = database
        self._on_change = on_change
        self._commands: list[Command] | None = None  # None while the file has a mistake
        self.intro = label(name="muted")
        self.body.addWidget(self.intro)
        self.table = table(["When I say", "Do this", "Then reply"], stretch=0)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda: self._edit())
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.body.addWidget(self.table, stretch=1)
        self.problem = label(name="error")
        self.problem.hide()
        self.body.addWidget(self.problem)
        row = QHBoxLayout()
        self.add = button("Add command", self.add_command, "primary")
        self.edit = button("Edit", self._edit)
        self.delete = button("Delete", self._delete, "danger")
        for widget in (self.add, self.edit, self.delete):
            row.addWidget(widget)
        row.addStretch()
        self.body.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        self.problem.hide()
        try:
            self._commands = load_commands(commands_path())
        except CommandError as error:
            self._commands = None
            self._show(str(error))
        commands = self._commands or []
        if commands or self._commands is None:
            text = (
                "Your own phrases. They go before everything on the Actions page. "
                "Changes work right away."
            )
        else:
            text = "You have no phrases of your own yet. Everything on the Actions page works."
        self.intro.setText(text)
        library = Library(self._database)
        fill(
            self.table,
            [[" | ".join(c.phrases), library.describe(c), " | ".join(c.replies)] for c in commands],
        )
        self._update_buttons()

    def _update_buttons(self) -> None:
        selected = self.table.currentRow() >= 0 and bool(self.table.selectedItems())
        self.add.setEnabled(self._commands is not None)
        self.edit.setEnabled(selected)
        self.delete.setEnabled(selected)

    def add_command(self, draft: Command | None = None) -> bool:
        """Ask for a new command, starting with this draft. Returns whether it was saved."""
        if self._commands is None:
            self.refresh()  # The file may have been repaired since.
        if self._commands is None:
            return False
        if CommandDialog(self.window(), self._commands, None, draft).exec():
            return self._save()
        return False

    def _edit(self) -> None:
        row = self.table.currentRow()
        if self._commands and row >= 0 and CommandDialog(self, self._commands, row).exec():
            self._save()

    def _delete(self) -> None:
        row = self.table.currentRow()
        if not self._commands or row < 0:
            return
        phrase = self._commands[row].phrases[0]
        if confirm(self, f"Delete the command “{phrase}”?", "Delete command"):
            del self._commands[row]
            self._save()

    def _save(self) -> bool:
        try:
            save_commands(commands_path(), self._commands or [])
        except (CommandError, OSError) as error:
            self.refresh()
            self._show(f"Not saved: {error}")
            return False
        self.refresh()
        self._on_change()
        return True

    def _show(self, message: str) -> None:
        self.problem.setText(message)
        self.problem.show()
