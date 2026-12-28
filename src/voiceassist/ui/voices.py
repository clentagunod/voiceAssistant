"""Saved voices: add, test, switch on or off, and delete. Shown in Settings."""

import contextlib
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
from voiceassist.core.rights import EVERYTHING, RIGHTS
from voiceassist.core.settings import SettingError
from voiceassist.runtime import load_voice_check, load_voiceprinter
from voiceassist.storage.database import LONGEST_VOICE_NAME, Database
from voiceassist.ui.downloads import ExtraDownload
from voiceassist.ui.engine import Engine
from voiceassist.ui.listening import ListeningDialog, open_paused
from voiceassist.ui.widgets import ComboBox, button, confirm, label, restyle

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
        self.may_do = label("This voice may do:", wrap=False)
        self.rights = ComboBox()
        self.rights.setAccessibleName("What this voice may do")
        for rights, name in RIGHTS.items():
            self.rights.addItem(name, rights)
        self.rights.activated.connect(self._change_rights)
        rights_row = QHBoxLayout()
        rights_row.addWidget(self.may_do)
        rights_row.addWidget(self.rights, stretch=1)
        self.message = label(name="muted")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.list)
        layout.addWidget(self.download)
        layout.addLayout(rights_row)
        layout.addLayout(row)
        layout.addWidget(self.message)
        self.refresh()

    def refresh(self) -> None:
        voices = self._database.voices()
        chosen = self._chosen()
        self.list.blockSignals(True)
        self.list.clear()
        for voice in voices:
            item = QListWidgetItem(voice.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if voice.enabled else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        # Always choose one, so that Delete works without clicking on a name first.
        names = [voice.name for voice in voices]
        self.list.setCurrentRow(names.index(chosen) if chosen in names else 0)
        self.list.blockSignals(False)
        self.list.setVisible(bool(voices))
        self.download.refresh()
        for widget in (self.add, self.test):
            widget.setVisible(not self.download.is_needed)
        for widget in (self.delete, self.may_do, self.rights):
            widget.setVisible(bool(voices))
        self._update_buttons()

        on = [v.name for v in voices if v.enabled]
        only_voices = self._only_voices()
        if only_voices and on:
            text = f"Only {_and(on)} can give commands."
            if all(v.rights != EVERYTHING for v in voices if v.enabled):
                text += " No voice may do everything now."
        elif only_voices:
            way_out = "Switch a voice on" if voices else "Add a voice"
            text = f"Nobody can give commands now. {way_out}, or choose General."
        elif on:
            text = "To obey only these voices, choose Voice Recognition above and save."
            if any(v.rights != EVERYTHING for v in voices):
                text += " What each voice may do only counts then."
        elif voices:
            text = "No saved voice is switched on. Switch one on to use Voice Recognition."
        else:
            text = "No voice is saved yet. Only numbers that describe it are kept, no recording."
        is_fine = on or not (voices or only_voices)
        restyle(self.message, "muted" if is_fine else "error")
        self.message.setText(text)

    def _only_voices(self) -> bool:
        return self._database.get("recognition.mode") == "voice"

    def _chosen(self) -> str:
        item = self.list.currentItem()
        return item.text() if item else ""

    def _update_buttons(self) -> None:
        voices = {voice.name: voice for voice in self._database.voices()}
        chosen = voices.get(self._chosen())
        self.test.setEnabled(any(voice.enabled for voice in voices.values()))
        self.delete.setEnabled(chosen is not None)
        self.rights.setEnabled(chosen is not None)
        if chosen:
            self.may_do.setText(f"{chosen.name} may do:")
            self.rights.choose(chosen.rights)

    def _switch(self, item: QListWidgetItem) -> None:
        self.list.setCurrentItem(item)  # A click on the tick box alone doesn't choose it.
        self._database.enable_voice(item.text(), item.checkState() is Qt.CheckState.Checked)
        self._changed()

    def _change_rights(self) -> None:
        if name := self._chosen():
            with contextlib.suppress(SettingError):  # Already deleted in the terminal.
                self._database.set_rights(name, self.rights.currentData())
            self._changed()

    def _add(self) -> None:
        open_paused(AddVoiceDialog(self, self._database), self._engine)
        self._changed()

    def _test(self) -> None:
        open_paused(TestVoiceDialog(self, self._database), self._engine)

    def _delete(self) -> None:
        name = self._chosen()
        if not name:
            return
        question = f"Delete the voice “{name}”?"
        on = [v.name for v in self._database.voices() if v.enabled]
        if self._only_voices() and on == [name]:
            question += (
                "\n\nIt is the only voice that is switched on. Without it, nobody can give "
                "commands until you switch on or add another voice, or choose General."
            )
        if confirm(self, question, "Delete voice"):
            with contextlib.suppress(SettingError):  # Already deleted in the terminal.
                self._database.delete_voice(name)
            self._changed()

    def _changed(self) -> None:
        self.refresh()
        self._on_change()


def _and(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
