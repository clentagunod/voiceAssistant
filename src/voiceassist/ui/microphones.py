"""The list of microphones in Settings, with Bluetooth headsets and a quick test."""

import contextlib
import threading

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from voiceassist.audio.devices import MicrophoneChoice, microphone_choices
from voiceassist.audio.recorder import loudness
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Engine
from voiceassist.ui.listening import ListeningDialog, open_paused
from voiceassist.ui.widgets import ComboBox, button, label

_CLEAR = 0.4  # loudness of speech that is easy to understand


class TestMicrophoneDialog(ListeningDialog):
    """Says whether speech arrives loud enough."""

    __test__ = False  # Not a pytest class, whatever its name suggests.

    def __init__(self, parent: QWidget, database: Database, microphone: str) -> None:
        super().__init__(parent, database, "Test the microphone")
        self._microphone = microphone
        self.text.setText("Say something. The circle should move while you speak.")
        for widget in (self.orb, self.text, self.message):
            self.layout_.addWidget(widget)
        self.layout_.addWidget(
            button("Close", self.accept), alignment=Qt.AlignmentFlag.AlignHCenter
        )

    def exec(self) -> int:
        self.listen(judge, self._microphone)
        return super().exec()


def judge(sentence: np.ndarray) -> str:
    if loudness(sentence) >= _CLEAR:
        return "I hear you well."
    return "I hear you, but quietly. Move closer, or turn the microphone up in the sound settings."


class MicrophonePanel(QWidget):
    """`box` is the field that Settings shows and saves. The rest belongs right below it."""

    _found = Signal(object)

    def __init__(self, database: Database, engine: Engine) -> None:
        super().__init__()
        self._database = database
        self._engine = engine
        self._names: dict[str, str] = {}
        self.box = ComboBox()
        self.again = button("Look again", self.look)
        self.again.setToolTip("Do this after you plug in a microphone or pair a headset")
        self.test = button("Test", self._test)
        self.message = label(name="muted")
        self.message.hide()
        row = QHBoxLayout()
        row.addWidget(self.again)
        row.addWidget(self.test)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 3)
        layout.addLayout(row)
        layout.addWidget(self.message)
        self._found.connect(self._show)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self.look()

    def look(self) -> None:
        """Asking Bluetooth can take seconds, so the window does not wait for it."""
        self.again.setEnabled(False)
        threading.Thread(target=self._look, name="microphones", daemon=True).start()

    def _look(self) -> None:
        try:
            choices = microphone_choices()
        except Exception:  # No sound system at all.
            choices = [MicrophoneChoice("", "System default")]
        with contextlib.suppress(RuntimeError):  # The window may be closed by now.
            self._found.emit(choices)

    def _show(self, choices: list[MicrophoneChoice]) -> None:
        self.again.setEnabled(True)
        chosen = self.box.currentData()
        self.box.clear()
        for choice in choices:
            away = "" if choice.is_here else ", not connected"
            self.box.addItem(choice.name + away, choice.key)
        if chosen is not None:
            self.box.choose(chosen, f"{_plain(chosen)} (not found)")
        headsets = any(choice.key.startswith("bluetooth:") for choice in choices)
        self.message.setVisible(not headsets)
        self.message.setText(
            "No Bluetooth headset is paired yet. Pair it in the system's Bluetooth settings, "
            "then press Look again."
        )

    def _test(self) -> None:
        dialog = TestMicrophoneDialog(self, self._database, self.box.currentData() or "")
        open_paused(dialog, self._engine)


def _plain(key: str) -> str:
    """Names from older versions can be read. Those of PipeWire and Bluetooth can't."""
    return "The saved microphone" if key.startswith(("source:", "bluetooth:")) else key
