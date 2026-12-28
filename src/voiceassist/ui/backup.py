"""Backup, at the end of Settings: one file with everything that the user made."""

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from voiceassist.backup import (
    BEFORE,
    BackupError,
    read_backup,
    restore_backup,
    save_backup,
    suggested_place,
)
from voiceassist.paths import data_dir
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Engine
from voiceassist.ui.listening import paused
from voiceassist.ui.widgets import button, confirm, label, restyle

_INTRO = (
    "One file with your commands, lists, class records, voices, profiles and settings, to bring "
    "them back here or on another computer. Your logins are not in it, but the names and scores of "
    "your students are, so keep it safe."
)
_KIND = "Backup (*.json)"


class BackupPanel(QWidget):
    restored = Signal()

    def __init__(self, database: Database, engine: Engine) -> None:
        super().__init__()
        self._database = database
        self._engine = engine
        self.save = button("Save a backup…", self._save)
        self.restore = button("Restore a backup…", self._restore)
        self.message = label(name="muted")
        self.message.hide()
        row = QHBoxLayout()
        row.addWidget(self.save)
        row.addWidget(self.restore)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.addWidget(label(_INTRO, "muted"))
        layout.addLayout(row)
        layout.addWidget(self.message)

    def refresh(self) -> None:
        self._say("")

    def _save(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save a backup", str(suggested_place()), _KIND
        )
        if not chosen:
            return
        path = Path(chosen)
        if path.suffix.lower() != ".json":
            path = path.with_name(f"{path.name}.json")
            if path.exists() and not confirm(self, f"Replace “{path.name}”?", "Replace"):
                return
        try:
            save_backup(self._database, path)
        except BackupError as error:
            self._say(str(error), "error")
        else:
            self._say(f"Saved as “{path.name}”.")

    def _restore(self) -> None:
        folder = str(suggested_place().parent)
        chosen, _ = QFileDialog.getOpenFileName(self, "Restore a backup", folder, _KIND)
        if not chosen:
            return
        try:
            backup = read_backup(Path(chosen))
            question = (
                f"Restore the backup from {backup.saved:%B %-d, %Y, %-I:%M %p}?\n\n"
                "It replaces your commands, lists, class records, voices, profiles and settings. "
                "What you have now is saved first. Only use a file that you saved yourself."
            )
            if not confirm(self, question, "Restore", "Cancel"):
                return
            # A list that is being filled in would otherwise go on under a number of another one.
            with paused(self._engine):
                if not self._engine.has_stopped:
                    raise BackupError("I'm still finishing something. Try it again after that.")
                problems = restore_backup(self._database, backup)
        except BackupError as error:
            self._say(str(error), "error")
            return
        self.restored.emit()
        before = f"What you had before is in {data_dir() / BEFORE}."
        self._say(" ".join(["Everything from the backup is back.", *problems, before]))

    def _say(self, text: str, name: str = "muted") -> None:
        restyle(self.message, name)
        self.message.setText(text)
        self.message.setVisible(bool(text))
