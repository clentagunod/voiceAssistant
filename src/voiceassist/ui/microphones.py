"""The microphone and the speaker in Settings, each with a list and a quick test."""

import contextlib
import threading
from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from voiceassist.audio.devices import microphone_choices
from voiceassist.audio.outputs import speaker_choices
from voiceassist.audio.pipewire import DeviceChoice
from voiceassist.audio.recorder import loudness
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Engine
from voiceassist.ui.listening import ListeningDialog, open_paused
from voiceassist.ui.models import VoiceSample
from voiceassist.ui.widgets import ComboBox, button, label, restyle

_CLEAR = 0.4  # loudness of speech that is easy to understand
_LOOK_MS = 100
_LEVELS = 15  # The number belongs to the last 1.5 seconds, or nobody could read it.
_TYPICAL = 80  # percentile. Speech is this loud in its vowels, and softer in between.
_HEAR_ME = "This is how you will hear me."


class TestMicrophoneDialog(ListeningDialog):
    """Shows how loud it is, and says whether speech arrives loud enough.

    `softest` is the limit in percent under which it would be ignored.
    """

    __test__ = False  # Not a pytest class, whatever its name suggests.

    def __init__(
        self, parent: QWidget, database: Database, microphone: str, softest: int = 0
    ) -> None:
        super().__init__(parent, database, "Test the microphone")
        self._microphone = microphone
        self._levels: deque[float] = deque(maxlen=_LEVELS)
        self.text.setText("Say something. The circle should move while you speak.")
        self.loudness = label(name="headline")
        self.loudness.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        limit = label(f"Below {softest} percent, I would ignore it.", "muted")
        limit.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        for widget in (self.orb, self.text, self.loudness, limit, self.message):
            self.layout_.addWidget(widget)
        limit.setVisible(softest > 0)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._show_loudness)
        self._timer.start(_LOOK_MS)
        self._show_loudness()
        self.layout_.addWidget(
            button("Close", self.accept), alignment=Qt.AlignmentFlag.AlignHCenter
        )

    def exec(self) -> int:
        self.listen(judge, self._microphone)
        return super().exec()

    def _show_loudness(self) -> None:
        self._levels.append(self._recorder.level if self._recorder else 0.0)
        percent = round(100 * float(np.percentile(self._levels, _TYPICAL)))
        self.loudness.setText(f"Loudness: {percent} percent")


def judge(sentence: np.ndarray) -> str:
    if loudness(sentence) >= _CLEAR:
        return "I hear you well."
    return "I hear you, but quietly. Move closer, or turn the microphone up in the sound settings."


class _DevicePanel(QWidget):
    """`box` is the field that Settings shows and saves. The rest belongs right below it."""

    _found = Signal(object)

    def __init__(self, find: Callable[[], list[DeviceChoice]], what: str, when: str) -> None:
        """`what` is it for, and `when` does it help to look again?"""
        super().__init__()
        self._find = find
        self._what = what
        self.box = ComboBox()
        self.again = button("Look again", self.look)
        self.again.setToolTip(when)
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
        threading.Thread(target=self._look, name=self._what, daemon=True).start()

    def _look(self) -> None:
        try:
            choices = self._find()
        except Exception:  # No sound system at all.
            choices = [DeviceChoice("", "System default")]
        with contextlib.suppress(RuntimeError):  # The window may be closed by now.
            self._found.emit(choices)

    def _show(self, choices: list[DeviceChoice]) -> None:
        self.again.setEnabled(True)
        chosen = self.box.currentData()
        self.box.clear()
        for choice in choices:
            away = "" if choice.is_here else ", not connected"
            self.box.addItem(choice.name + away, choice.key)
        if chosen is not None:
            # Names from older versions can be read. Those of PipeWire and Bluetooth can't.
            is_code = chosen.startswith(("source:", "sink:", "bluetooth:"))
            name = f"The saved {self._what}" if is_code else chosen
            self.box.choose(chosen, f"{name} (not found)")

    def _test(self) -> None:
        raise NotImplementedError


class MicrophonePanel(_DevicePanel):
    def __init__(
        self, database: Database, engine: Engine, softest: Callable[[], int] = int
    ) -> None:
        """`softest` gives the limit that is filled in on the page."""
        when = "Do this after you plug in a microphone or pair a headset"
        super().__init__(lambda: microphone_choices(), "microphone", when)
        self._database = database
        self._engine = engine
        self._softest = softest

    def _show(self, choices: list[DeviceChoice]) -> None:
        super()._show(choices)
        headsets = any(choice.key.startswith("bluetooth:") for choice in choices)
        self.message.setVisible(not headsets)
        self.message.setText(
            "No Bluetooth headset is paired yet. Pair it in the system's Bluetooth settings, "
            "then press Look again."
        )

    def _test(self) -> None:
        microphone = self.box.currentData() or ""
        dialog = TestMicrophoneDialog(self, self._database, microphone, self._softest())
        open_paused(dialog, self._engine)


class SpeakerPanel(_DevicePanel):
    def __init__(self, get: Callable[[str], Any]) -> None:
        """`get` gives a saved setting."""
        when = "Do this after you plug in headphones or connect a Bluetooth headset"
        super().__init__(lambda: speaker_choices(), "speaker", when)
        self._get = get
        self._sample = VoiceSample()
        self._sample.done.connect(self._on_played)

    def _test(self) -> None:
        self.test.setEnabled(False)
        self.message.hide()
        self._sample.start(self._get("voice.model"), self._get, self.box.currentData(), _HEAR_ME)

    def _on_played(self, problem: str) -> None:
        self.test.setEnabled(True)
        restyle(self.message, "error")
        self.message.setText(problem)
        self.message.setVisible(bool(problem))
