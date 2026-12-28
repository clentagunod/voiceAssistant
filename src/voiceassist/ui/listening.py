"""A window that listens while it is open, for adding voices and for tests."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

import numpy as np
from PySide6.QtCore import QCoreApplication, QEventLoop, Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

from voiceassist.storage.database import Database
from voiceassist.ui.engine import Engine, VoiceRecorder
from voiceassist.ui.orb import Mood, Orb
from voiceassist.ui.widgets import label, restyle

_STOP_SECONDS = 5


class ListeningDialog(QDialog):
    """Shows a circle that follows the voice, and calls _on_heard() after each sentence."""

    def __init__(self, parent: QWidget, database: Database, title: str) -> None:
        super().__init__(parent)
        self._database = database
        self._recorder: VoiceRecorder | None = None
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        self.orb = Orb(lambda: self._recorder.level if self._recorder else 0.0)
        self.orb.setEnabled(False)
        self.orb.setFixedHeight(150)
        self.text = label(name="detail")
        self.text.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.text.setMinimumHeight(48)
        self.message = label(name="muted")
        self.message.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.message.setMinimumHeight(40)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(24, 24, 24, 24)
        self.layout_.setSpacing(12)

    def listen(self, use: Callable[[np.ndarray], object], microphone: str | None = None) -> None:
        """Start. `microphone` is the key of another one than in the settings."""
        self.orb.set_mood(Mood.WORKING)
        self._say("Opening the microphone…")
        self._recorder = VoiceRecorder(self._database, use, microphone)
        self._recorder.ready.connect(self._on_ready)
        self._recorder.heard.connect(self._on_heard)
        self._recorder.failed.connect(self._on_failed)
        self._recorder.start()

    def _on_ready(self) -> None:
        self.orb.set_mood(Mood.HEARING)
        self._say("")

    def _on_heard(self, result: object) -> None:
        self._say(str(result))

    def _on_failed(self, problem: str) -> None:
        self.orb.set_mood(Mood.PROBLEM)
        self._say(problem, "error")

    def _say(self, text: str, name: str = "muted") -> None:
        restyle(self.message, name)
        self.message.setText(text)

    def done(self, result: int) -> None:
        if self._recorder:
            self._recorder.stop()
        super().done(result)


@contextmanager
def paused(engine: Engine) -> Iterator[None]:
    """Stop the assistant meanwhile. It goes on afterwards if it was on."""
    was_running, was_asleep = engine.is_running, engine.is_asleep
    engine.stop(wait_seconds=_STOP_SECONDS)
    # Its last signals are still waiting. Until they arrive, it seems to be on.
    QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
    try:
        yield
    finally:
        if was_running:
            engine.start(was_asleep)


def open_paused(dialog: QDialog, engine: Engine) -> None:
    """Without the assistant, or it would carry out what is said to the dialog."""
    with paused(engine):
        dialog.exec()
