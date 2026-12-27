"""Saved voices: add, test, switch on or off, and delete. Shown in Settings."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from voiceassist.audio.enroll import SENTENCES, Enrollment
from voiceassist.core.settings import SettingError
from voiceassist.runtime import load_voice_check, load_voiceprinter
from voiceassist.storage.database import LONGEST_VOICE_NAME, Database
from voiceassist.ui.downloads import ExtraDownload
from voiceassist.ui.engine import Engine
from voiceassist.ui.listening import ListeningDialog, open_paused
from voiceassist.ui.widgets import button, confirm, label, restyle

_LIST_HEIGHT = 132


class AddVoiceDialog(ListeningDialog):
    """Asks for a name, then for a few sentences read aloud."""

    def __init__(self, parent: QWidget, database: Database) -> None:
        super().__init__(parent, database, "Add a voice")
        self._enrollment = Enrollment(load_voiceprinter())
        self.name = QLineEdit()
        self.name.setAccessibleName("Name of this voice")
        self.name.setPlaceholderText("Whose voice is this? For example: Clent")
        self.name.setMaxLength(LONGEST_VOICE_NAME)
        self.name.textChanged.connect(self._check_name)
        self.progress = QProgressBar()
        self.progress.setMaximum(len(SENTENCES))
        self.progress.setFormat("%v of %m")
        self.start = button("Start reading", self._start, "primary")
        self.start.setDefault(True)
        self.close_ = button("Cancel", self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.close_)
        buttons.addWidget(self.start)
        self.text.setText(
            f"You will read {len(SENTENCES)} short sentences. Use the microphone and the place "
            "you will teach from, and speak the way you normally do."
        )
        for widget in (self.name, self.orb, self.text, self.progress, self.message):
            self.layout_.addWidget(widget)
        self.layout_.addLayout(buttons)
        self._check_name()

    def _check_name(self) -> None:
        name = self.name.text().strip().casefold()
        self.start.setEnabled(bool(name))
        replaces = name in (v.name.casefold() for v in self._database.voices())
        self._say("This name is already saved. Reading again replaces it." if replaces else "")

    def _start(self) -> None:
        self.start.hide()
        self.name.setEnabled(False)
        self.listen(self._enrollment.add)

    def _on_ready(self) -> None:
        super()._on_ready()
        self._show_sentence()

    def _show_sentence(self) -> None:
        self.text.setText(f"Read aloud:\n“{self._enrollment.sentence}”")
        self.progress.setValue(self._enrollment.accepted)

    def _on_heard(self, result: object) -> None:
        if self.result() == QDialog.DialogCode.Accepted:
            return  # A last sentence arrived after everything was saved.
        if self._enrollment.is_complete:
            self._save()
            return
        self._say(str(result) or "Good. Now the next one.", "error" if result else "muted")
        self._show_sentence()

    def _save(self) -> None:
        self.progress.setValue(self._enrollment.accepted)
        try:
            self._database.save_voice(self._enrollment.result(self.name.text()))
        except SettingError as error:
            self._on_failed(str(error))
            return
        self.accept()


class TestVoiceDialog(ListeningDialog):
    """Shows who it hears, so you can see whether you are recognized before relying on it."""

    __test__ = False  # Not a pytest class, whatever its name suggests.

    def __init__(self, parent: QWidget, database: Database) -> None:
        super().__init__(parent, database, "Test the saved voices")
        self.text.setText("Say anything, for example “next slide please”. Let others try too.")
        for widget in (self.orb, self.text, self.message):
            self.layout_.addWidget(widget)
        self.layout_.addWidget(
            button("Close", self.accept), alignment=Qt.AlignmentFlag.AlignHCenter
        )

    def exec(self) -> int:
        self.listen(load_voice_check(self._database))
        return super().exec()


class VoicesPanel(QWidget):
    def __init__(self, database: Database, engine: Engine, on_change: Callable[[], None]) -> None:
        super().__init__()
        self._database = database
        self._engine = engine
        self._on_change = on_change

        self.list = QListWidget()
        self.list.setObjectName("list")
        self.list.setAccessibleName("Saved voices")
        self.list.setMaximumHeight(_LIST_HEIGHT)
        self.list.itemChanged.connect(self._switch)
        self.list.itemSelectionChanged.connect(self._update_buttons)
        self.download = ExtraDownload("recognition", "Download voice recognition (27 MB)")
        self.download.finished.connect(self.refresh)
        self.add = button("Add a voice", self._add)
        self.test = button("Test", self._test)
        self.delete = button("Delete", self._delete, "danger")
        row = QHBoxLayout()
        for widget in (self.add, self.test, self.delete):
            row.addWidget(widget)
        row.addStretch()
        self.message = label(name="muted")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.list)
        layout.addWidget(self.download)
        layout.addLayout(row)
        layout.addWidget(self.message)
        self.refresh()

    def refresh(self) -> None:
        voices = self._database.voices()
        self.list.blockSignals(True)
        self.list.clear()
        for voice in voices:
            item = QListWidgetItem(voice.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if voice.enabled else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.list.setVisible(bool(voices))
        self.download.refresh()
        for widget in (self.add, self.test, self.delete):
            widget.setVisible(not self.download.is_needed)
        self._update_buttons()

        on = [v.name for v in voices if v.enabled]
        if self._database.get("recognition.mode") == "voice":
            text = (
                f"Only {_and(on)} can give commands."
                if on
                else "Nobody can give commands now. Switch a voice on, or choose General."
            )
        elif on:
            text = "To obey only these voices, choose Voice Recognition above and save."
        else:
            text = "No voice is saved yet. Only numbers that describe it are kept, no recording."
        restyle(self.message, "muted" if on or not voices else "error")
        self.message.setText(text)

    def _update_buttons(self) -> None:
        self.test.setEnabled(any(v.enabled for v in self._database.voices()))
        self.delete.setEnabled(self.list.currentItem() is not None)

    def _switch(self, item: QListWidgetItem) -> None:
        self._database.enable_voice(item.text(), item.checkState() is Qt.CheckState.Checked)
        self._changed()

    def _add(self) -> None:
        open_paused(AddVoiceDialog(self, self._database), self._engine)
        self._changed()

    def _test(self) -> None:
        open_paused(TestVoiceDialog(self, self._database), self._engine)

    def _delete(self) -> None:
        item = self.list.currentItem()
        if item and confirm(self, f"Delete the voice “{item.text()}”?", "Delete voice"):
            self._database.delete_voice(item.text())
            self._changed()

    def _changed(self) -> None:
        self.refresh()
        self._on_change()


def _and(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
