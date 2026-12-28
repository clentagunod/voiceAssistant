"""Profiles, at the top of Settings: all settings under a name, to change them at once."""

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from voiceassist.core.settings import SettingError
from voiceassist.profiles import LONGEST_NAME, PREVIOUS, Profiles, check_name
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Engine
from voiceassist.ui.widgets import ComboBox, FormDialog, button, confirm, label

_INTRO = (
    "A profile is all settings under one name, such as for an exam. Say “{name}, use the exam "
    f"profile” to change to it. What you had before is kept as “{PREVIOUS}”, unless it has a name."
)

_IN_USE = " (in use)"


class NameDialog(FormDialog):
    """Asks what to call the present settings."""

    def __init__(self, parent: QWidget, profiles: Profiles) -> None:
        super().__init__(parent, "Save as a profile", "Save")
        self._profiles = profiles
        self.name = QLineEdit()
        self.name.setAccessibleName("Name of the profile")
        self.name.setPlaceholderText("Exam")
        self.name.setMaxLength(LONGEST_NAME)
        self.name.textChanged.connect(self._look)
        self.note = label(name="muted")
        self.form.addRow("Name", self.name)
        self.form.addRow("", self.note)
        self._look()

    def _look(self) -> None:
        is_known = self._profiles.find(self.name.text()) is not None
        self.note.setText(
            "This name is already saved. Saving again replaces it."
            if is_known
            else "All settings on this page are saved with it, and the models in use."
        )

    def check(self) -> str:
        try:
            check_name(self.name.text())
        except SettingError as error:
            return f"{error}."
        return ""


class ProfilesPanel(QWidget):
    used = Signal(bool)  # All settings are different. True if some only count from the start.
    changed = Signal()  # One was saved or deleted.

    def __init__(self, database: Database, engine: Engine, save: Callable[[], bool]) -> None:
        """`save` saves what is on the page, and tells whether it could."""
        super().__init__()
        self._database = database
        self._engine = engine
        self._save_page = save
        self._profiles = Profiles(database)
        self._used: list[int] = []  # Two of them can be the same.
        self.intro = label(name="muted")
        self.box = ComboBox()
        self.box.setAccessibleName("Profile")
        self.box.currentIndexChanged.connect(self._update_buttons)
        self.use = button("Use", self._use)
        self.delete = button("Delete", self._delete, "danger")
        self.save = button("Save as a profile…", self._save)
        self.message = label(name="muted")
        self.message.hide()
        row = QHBoxLayout()
        row.addWidget(self.box, stretch=1)
        row.addWidget(self.use)
        row.addWidget(self.delete)
        row.addWidget(self.save)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.addWidget(self.intro)
        layout.addLayout(row)
        layout.addWidget(self.message)
        self.refresh()

    def refresh(self) -> None:
        self.intro.setText(_INTRO.format(name=self._database.get("assistant.name")))
        self._say("")
        chosen, entries = self.box.currentData(), self._profiles.all()
        self._used = [e.number for e in entries if self._profiles.is_in_use(e.value)]
        self.box.clear()
        for entry in entries:
            mark = _IN_USE if entry.number in self._used else ""
            self.box.addItem(entry.value.name + mark, entry.number)
        best = self.box.findData(self._used[0] if self._used else chosen)
        self.box.setCurrentIndex(max(best, 0) if entries else -1)
        self.box.setPlaceholderText("" if entries else "No profiles yet")
        self.box.setEnabled(bool(entries))
        self._update_buttons()

    def _update_buttons(self) -> None:
        number = self.box.currentData()
        self.delete.setEnabled(number is not None)
        self.use.setEnabled(number is not None and number not in self._used)

    def _use(self) -> None:
        try:
            change = self._profiles.use(self.box.currentData())
        except SettingError as error:
            self._say(f"{error}.")
            return
        self.used.emit(change.needs_restart)
        self._say(change.report(self._engine.is_running))

    def _delete(self) -> None:
        name = self.box.currentText().removesuffix(_IN_USE)
        question = f"Delete the profile “{name}”? The settings stay as they are now."
        if confirm(self, question, "Delete"):
            self._profiles.remove(self.box.currentData())
            self.refresh()
            self.changed.emit()

    def _save(self) -> None:
        dialog = NameDialog(self, self._profiles)
        if dialog.exec() and self._save_page():
            name = self._profiles.save(dialog.name.text())
            self.refresh()
            self.changed.emit()
            self._say(f"Saved as “{name}”.")
        dialog.deleteLater()

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))
