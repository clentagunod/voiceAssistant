"""Runs the assistant on a background thread and reports to the window through signals."""

import logging
import threading
from collections.abc import Callable
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, Signal, Slot

from voiceassist.core.assistant import Assistant, Problem, State
from voiceassist.core.commands import Command, CommandError
from voiceassist.core.numbers import Value
from voiceassist.core.settings import SettingError
from voiceassist.models import DownloadCancelled, ModelError, download_models
from voiceassist.paths import models_dir
from voiceassist.runtime import (
    MicrophoneError,
    keep_listening,
    open_microphone,
    own_commands,
    parts_in_use,
)
from voiceassist.storage.database import Database
from voiceassist.ui.orb import Mood

log = logging.getLogger(__name__)
_MOODS = {
    State.STOPPED: Mood.OFF,
    State.ASLEEP: Mood.ASLEEP,
    State.WAITING: Mood.LISTENING,
    State.ATTENTIVE: Mood.HEARING,
    State.HEARING: Mood.HEARING,
    State.THINKING: Mood.WORKING,
    State.SPEAKING: Mood.SPEAKING,
}
_EXPECTED = (CommandError, SettingError, ModelError, MicrophoneError)


class Engine(QObject):
    """Signals are delivered on the window's own thread, so pages may update freely."""

    event = Signal(object)  # any Event of core/assistant.py
    loading = Signal()
    failed = Signal(str)
    finished = Signal()
    mood_changed = Signal(object)
    trouble = Signal(str)  # something that was clicked could not be done

    def __init__(self, database: Database) -> None:
        super().__init__()
        self._database = database
        self._assistant: Assistant | None = None
        self._thread: threading.Thread | None = None
        self._cancelled = threading.Event()
        self._outdated = threading.Event()  # Something was changed that only counts from the start.
        self._running = False
        self._live_words = False
        self._start_asleep = False
        self.models: set[str] = set()  # what a running assistant has loaded
        self.free_wording = ""  # A loaded Qwen model may only be writing replies.
        self.mood = Mood.OFF
        # Both circles follow mood_changed, so they can never show different states.
        self.loading.connect(self._on_loading)
        self.event.connect(self._follow)
        self.failed.connect(self._on_failed)
        self.finished.connect(self._on_finished)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_asleep(self) -> bool:
        return self.mood is Mood.ASLEEP

    @property
    def has_stopped(self) -> bool:
        """True once the background thread has really ended."""
        return self._thread is None or not self._thread.is_alive()

    @property
    def level(self) -> float:
        """Microphone loudness from 0 to 1."""
        assistant = self._assistant
        return assistant.level if assistant else 0.0

    def set_live_words(self, wanted: bool) -> None:
        self._live_words = wanted
        if self._assistant:
            self._assistant.live_words = wanted

    def start(self, asleep: bool = False) -> None:
        """Start listening, or with `asleep` only wait for its name."""
        if self._running:
            return
        self._start_asleep = asleep
        if self._thread:
            self._thread.join()  # Already past its last signal, so this returns at once.
        self._running = True
        self._cancelled.clear()
        self._outdated.clear()
        self.loading.emit()
        self._thread = threading.Thread(target=self._work, name="assistant", daemon=True)
        self._thread.start()

    def stop(self, wait_seconds: float = 0) -> None:
        self._cancelled.set()
        if self._assistant:
            self._assistant.stop()
        if wait_seconds and self._thread:
            self._thread.join(wait_seconds)

    @property
    def can_sleep(self) -> bool:
        assistant = self._assistant
        return assistant is not None and assistant.can_sleep

    def toggle(self) -> None:
        """Start, go to sleep, or wake up."""
        assistant = self._assistant
        if not self._running:
            self.start()
        elif assistant and self.is_asleep:
            assistant.wake()
        elif assistant:
            assistant.sleep()

    def press_talk(self) -> None:
        if self._assistant:
            self._assistant.press_talk()

    def submit_text(self, text: str) -> None:
        if self._assistant:
            self._assistant.submit_text(text)

    def carry_out(self, command: Command, value: Value | None = None) -> None:
        """Do what was clicked in the window, without a word. LibreOffice must only be used from
        one thread, so a running assistant does it."""
        from voiceassist.actions.library import Library
        from voiceassist.actions.runner import ActionRunner

        def work(runner: ActionRunner) -> None:
            try:
                runner.run(command, value)
            except RuntimeError as error:  # an ActionError or an ImpressError
                self.trouble.emit(str(error))

        if assistant := self._assistant:
            assistant.run_later(lambda: work(assistant.runner))
        else:
            may_open = Library(self._database).may_open
            runner = ActionRunner(self._database, may_open=may_open, show=self.event.emit)
            threading.Thread(target=work, args=(runner,), name="clicked", daemon=True).start()

    def reload(self, commands: list[Command], starts_again: bool = False) -> None:
        """Use these commands and the changed settings right away.

        Some settings only count from the start. With `starts_again`, that is as soon as nothing is
        running that would end by it, such as a timer.
        """
        if starts_again:
            self._outdated.set()  # One that is still loading may have read the old settings.
        if self._assistant:
            self._assistant.request_reload(commands, starts_again)

    def restart(self) -> None:
        """Start again for what was chosen meanwhile, as soon as nothing is running that would end
        by it. Raises a CommandError if it couldn't start any more with the user's own commands."""
        self.reload(own_commands(), starts_again=True)

    @Slot()
    def _on_loading(self) -> None:
        self.models = parts_in_use(self._database)
        self.free_wording = (
            self._database.get("language.model") if self._database.get("language.enabled") else ""
        )
        self._set_mood(Mood.WORKING)

    @Slot(object)
    def _follow(self, event: object) -> None:
        if isinstance(event, Problem):
            self._set_mood(Mood.PROBLEM)
        elif isinstance(event, State):
            # Keep showing a problem that ended the session until the next start.
            if event is State.STOPPED and self.mood is Mood.PROBLEM:
                return
            self._set_mood(_MOODS[event])

    @Slot(str)
    def _on_failed(self, _message: str) -> None:
        self._set_mood(Mood.PROBLEM)

    @Slot()
    def _on_finished(self) -> None:
        self._running = False
        self.models = set()
        self.free_wording = ""

    def _set_mood(self, mood: Mood) -> None:
        if mood is not self.mood:
            self.mood = mood
            self.mood_changed.emit(mood)

    def _begin(self, assistant: Assistant) -> bool:
        assistant.live_words = self._live_words
        self._assistant = assistant
        if self._outdated.is_set():
            assistant.request_reload(own_commands(), starts_again=True)
        return not self._cancelled.is_set()

    def _before_again(self) -> None:
        self._assistant = None
        self._outdated.clear()
        self.loading.emit()

    def _work(self) -> None:
        try:
            keep_listening(
                self._database,
                self.event.emit,
                self._begin,
                self._before_again,
                asleep=self._start_asleep,
            )
        except _EXPECTED as error:
            self.failed.emit(str(error))
        except Exception as error:
            log.exception("The assistant stopped unexpectedly")
            self.failed.emit(f"The assistant stopped unexpectedly: {error}")
        finally:
            self._assistant = None
            self.event.emit(State.STOPPED)
            self.finished.emit()


class Downloader(QObject):
    progress = Signal(str, int, int)
    done = Signal(str)  # empty when successful or cancelled, otherwise the problem

    def __init__(self) -> None:
        super().__init__()
        self._cancelled = threading.Event()

    def start(self, *parts: str) -> None:
        self._cancelled.clear()
        threading.Thread(target=self._work, args=parts, name="download", daemon=True).start()

    def cancel(self) -> None:
        self._cancelled.set()

    def _work(self, *parts: str) -> None:
        try:
            # Sizes are sent in KB because Qt's int is 32-bit.
            download_models(
                models_dir(),
                *parts,
                progress=lambda name, d, t: self.progress.emit(name, d // 1024, t // 1024),
                is_cancelled=self._cancelled.is_set,
            )
        except DownloadCancelled:
            self.done.emit("")
        except ModelError as error:
            self.done.emit(str(error))
        else:
            self.done.emit("")


class VoiceRecorder(QObject):
    """Listens for whole sentences on a background thread, for adding and testing voices."""

    ready = Signal()
    heard = Signal(object)  # whatever `use` returned for a sentence
    failed = Signal(str)

    def __init__(
        self,
        database: Database,
        use: Callable[[np.ndarray], Any],
        microphone: str | None = None,
    ) -> None:
        super().__init__()
        self._database = database
        self._use = use
        self._microphone = microphone
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None
        self.level = 0.0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._work, name="recorder", daemon=True)
        self._thread.start()

    def stop(self, wait_seconds: float = 3) -> None:
        self._stopped.set()
        if self._thread:
            self._thread.join(wait_seconds)

    def _work(self) -> None:
        from voiceassist.audio.enroll import PAUSE_MS, spoken_sentences
        from voiceassist.audio.recorder import SentenceSplitter, SpeechDetector

        try:
            splitter = SentenceSplitter(SpeechDetector(), PAUSE_MS)
            with open_microphone(self._database, key=self._microphone) as microphone:
                self.ready.emit()

                def stopped() -> bool:
                    self.level = microphone.level
                    return self._stopped.is_set()

                for sentence in spoken_sentences(microphone, splitter, stopped):
                    self.heard.emit(self._use(sentence))
            if not self._stopped.is_set():
                self.failed.emit("The microphone was disconnected.")
        except _EXPECTED as error:
            self.failed.emit(str(error))
        except Exception as error:
            log.exception("The recording stopped unexpectedly")
            self.failed.emit(f"The recording stopped unexpectedly: {error}")
        finally:
            self.level = 0.0
