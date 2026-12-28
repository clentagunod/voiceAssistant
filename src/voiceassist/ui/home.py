"""Home: the listening circle, the words it hears, and its answer."""

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QProgressBar, QVBoxLayout, QWidget

from voiceassist.core.assistant import (
    Heard,
    Ignored,
    ModeChanged,
    Notice,
    Outcome,
    Preview,
    Problem,
    SettingsChanged,
    State,
)
from voiceassist.core.commands import CommandError
from voiceassist.runtime import missing_for_start, own_commands, parts_for_start
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Downloader, Engine
from voiceassist.ui.icons import icon
from voiceassist.ui.orb import Orb
from voiceassist.ui.theme import INK
from voiceassist.ui.widgets import Page, button, label, restyle

_KEEP_REPLY_MS = 7000
_KEEP_OTHER_SPEECH_MS = 2500
_LONGEST_TEXT = 110
_WORDS_HEIGHT = 132


class HomePage(Page):
    shrink_requested = Signal()

    def __init__(self, database: Database, engine: Engine) -> None:
        super().__init__()
        self._database = database
        self._engine = engine
        self._downloader = Downloader()
        self._downloading = False
        self._state = State.STOPPED
        self._mode = ""  # what it does with everything it hears, such as typing it
        self._showing_words = False
        self._back_to_state = QTimer(self)
        self._back_to_state.setSingleShot(True)
        self._back_to_state.timeout.connect(self._show_state)

        self.greeting = label(name="title")
        self.commands_problem = label(name="error")
        self.shrink = button("Shrink", self.shrink_requested.emit)
        self.shrink.setIcon(icon("shrink", INK))
        self.shrink.setIconSize(QSize(16, 16))
        self.shrink.setToolTip("Keep working as a small circle (Ctrl+M)")
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(self.greeting)
        titles.addWidget(self.commands_problem)
        self.turn_off = button("Turn off", self.stop_listening)
        self.turn_off.setToolTip("Stop completely, so that calling the name does nothing either")
        top = QHBoxLayout()
        top.addLayout(titles, stretch=1)
        top.addWidget(self.turn_off, alignment=Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.shrink, alignment=Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)

        self.orb = Orb(lambda: engine.level)
        self.orb.clicked.connect(lambda: self.toggle_listening())
        engine.mood_changed.connect(self.orb.set_mood)
        self.body.addWidget(self.orb, stretch=1)
        self.headline = label(name="headline")
        self.detail = label(name="detail")
        words = QWidget()
        # Room for two lines of each, so the circle does not jump when the words wrap.
        words.setFixedHeight(_WORDS_HEIGHT)
        lines = QVBoxLayout(words)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(8)
        for text in (self.headline, self.detail):
            text.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            lines.addWidget(text)
        lines.addStretch()
        self.body.addWidget(words)

        self.problem = label(name="error")
        self.problem.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.problem.hide()
        self.body.addWidget(self.problem)
        self.progress = QProgressBar()
        self.progress.hide()
        self.body.addWidget(self.progress)
        self.download = button("Download voice models", self._download, "primary")
        self.body.addWidget(self.download, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.talk = button("Talk", engine.press_talk)
        self.talk.setToolTip("Give one command without saying its name (Ctrl+Space)")
        self.talk.setShortcut("Ctrl+Space")
        self.typed = QLineEdit()
        self.typed.setAccessibleName("Type a command")
        self.typed.returnPressed.connect(self._send)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.talk)
        row.addWidget(self.typed, stretch=1)
        self.body.addLayout(row)

        engine.event.connect(self._on_event)
        engine.loading.connect(self._on_loading)
        engine.failed.connect(self._show_problem)
        engine.finished.connect(self._on_finished)
        self._downloader.progress.connect(self._on_progress)
        self._downloader.done.connect(self._on_downloaded)
        self.refresh()

    def refresh(self) -> None:
        self.greeting.setText(self._database.get("assistant.name"))
        try:
            own_commands()
            self.commands_problem.hide()
        except CommandError as error:
            self.commands_problem.setText(f"Your own commands can't be used. {error}")
            self.commands_problem.show()
        self._update_controls()
        if not self._showing_words and not self._is_busy():
            self._show_state()

    def toggle_listening(self) -> None:
        self.problem.hide()
        if missing_for_start(self._database):
            self._show_problem("Download the voice models first.")
        elif self._engine.is_running and not self._engine.can_sleep:
            self.stop_listening()
        else:
            self._engine.toggle()

    def stop_listening(self) -> None:
        """Turn off completely."""
        self._engine.stop()
        self.orb.setEnabled(False)
        self._say("Stopping…")

    def close_down(self) -> None:
        """The window closes, so nothing may be looked up for it any more."""
        self._back_to_state.stop()

    # --- What the assistant reports -----------------------------------------------------

    def _on_loading(self) -> None:
        self._say("Getting ready…", "Loading the voice models. This takes a few seconds.")
        self._update_controls()

    def _on_finished(self) -> None:
        self.orb.setEnabled(True)
        self._state = State.STOPPED
        if not self._back_to_state.isActive():  # Let a last reply stay readable.
            self._show_state()
        self._update_controls()

    def _on_event(self, event: object) -> None:
        if isinstance(event, State):
            self._state = event
            if event is State.HEARING:
                self._end_words()  # A new sentence starts.
            if not self._showing_words and self._engine.is_running:
                self._show_state()
            self._update_controls()
        elif isinstance(event, Preview):
            self._say(event.text)
            self._showing_words = True
        elif isinstance(event, Heard):
            self._say(event.text, event.voice)
            self._keep_words(_KEEP_REPLY_MS if event.addressed else _KEEP_OTHER_SPEECH_MS)
        elif isinstance(event, Ignored):
            self._say("Listening…", "Ignored a voice I don't know.")
            self._keep_words(_KEEP_OTHER_SPEECH_MS)
        elif isinstance(event, Outcome):
            name = self._database.get("assistant.name")
            self.detail.setText(f"{name}: {event.message or 'Done.'}")
            seconds = self._database.get("assistant.reply_seconds") if event.kind == "asked" else 0
            self._keep_words(max(_KEEP_REPLY_MS, round(seconds * 1000)))
        elif isinstance(event, Problem):
            self._show_problem(event.message)
        elif isinstance(event, Notice):
            self._show_problem(event.message, "muted")
        elif isinstance(event, ModeChanged):
            self._mode = event.explanation
        elif isinstance(event, SettingsChanged):
            self.refresh()

    def _keep_words(self, milliseconds: int) -> None:
        """Leave the words on screen for a moment before returning to "Listening…"."""
        self._showing_words = True
        self._back_to_state.start(milliseconds)

    def _end_words(self) -> None:
        self._showing_words = False
        self._back_to_state.stop()

    def _show_state(self) -> None:
        self._end_words()
        name = self._database.get("assistant.name")
        if self._state is State.STOPPED:
            if missing_for_start(self._database):
                self._say(
                    "One download to go",
                    "The voice models are needed once. After that, everything works offline.",
                )
            else:
                self._say("Not listening", "Click the circle to start.")
        elif self._state is State.ASLEEP:
            self._say("Asleep", f"Say “{name}” or click the circle to wake me.")
        elif self._state is State.WAITING and self._mode:
            self._say("Listening…", self._mode)
        elif self._state is State.WAITING:
            mode = self._database.get("assistant.mode")
            if mode == "name" and self._database.get("recognition.mode") == "voice":
                mode = "always"  # Saved voices need no name.
            waiting = {
                "name": f"Say “{name}, next slide”.",
                "button": "Press Talk, then say a command.",
                "always": "Say a command, such as “next slide”.",
            }[mode]
            self._say("Listening…", f"{waiting} Click the circle when you need a break.")
        elif self._state is State.ATTENTIVE:
            self._say("Go ahead…", "I'm waiting for your command or answer.")
        elif self._state is State.THINKING:
            self._say("Working…")
        elif self._state is State.SPEAKING:
            self._say("Speaking…")
        else:
            self._say("Listening…")

    def _say(self, headline: str, detail: str = "") -> None:
        if len(headline) > _LONGEST_TEXT:  # Keep the newest words of a long sentence.
            headline = "…" + headline[-_LONGEST_TEXT:].partition(" ")[2]
        self.headline.setText(headline)
        self.detail.setText(detail)

    def _show_problem(self, message: str, name: str = "error") -> None:
        restyle(self.problem, name)
        self.problem.setText(message)
        self.problem.setVisible(bool(message))

    # --- Controls -----------------------------------------------------------------------

    def _is_busy(self) -> bool:
        """Loading or stopping: a message is already on screen."""
        return self._engine.is_running and self._state is State.STOPPED or not self.orb.isEnabled()

    def _update_controls(self) -> None:
        missing = missing_for_start(self._database)
        ready = not missing
        live = self._engine.is_running and self._state is not State.STOPPED
        is_idle = self._state in (State.STOPPED, State.ASLEEP)
        self.orb.setToolTip("Start listening" if is_idle else "Stop listening")
        self.turn_off.setVisible(live)
        self.orb.setVisible(ready)
        self.shrink.setVisible(ready)
        # Without Talk, nobody could give a command if it only listens after that button.
        by_button = self._database.get("assistant.mode") == "button"
        has_bar = self._database.get("window.talk_bar")
        self.talk.setVisible(ready and (has_bar or by_button))
        self.typed.setVisible(ready and has_bar)
        self.talk.setEnabled(live)
        self.typed.setEnabled(live)
        self.typed.setPlaceholderText(
            "Or type a command, such as: next slide" if live else "Start listening to use commands"
        )
        megabytes = round(sum(file.size for file in missing) / 1_000_000)
        self.download.setText(f"Download voice models ({megabytes} MB)")
        self.download.setVisible(not ready)
        self.download.setEnabled(not self._downloading)

    def _send(self) -> None:
        text = self.typed.text().strip()
        if text:
            self._engine.submit_text(text)
            self.typed.clear()

    def _download(self) -> None:
        self._downloading = True
        self.problem.hide()
        self.progress.setValue(0)
        self.progress.show()
        self.download.setEnabled(False)
        self._downloader.start(*parts_for_start(self._database))

    def _on_progress(self, name: str, done: int, total: int) -> None:
        self.progress.setMaximum(total)
        self.progress.setValue(done)
        self.progress.setFormat(f"{name}  %p%")

    def _on_downloaded(self, problem: str) -> None:
        self._downloading = False
        self.progress.hide()
        if problem:
            self._show_problem(problem)
        self.refresh()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() == Qt.Key.Key_Escape and self._engine.is_running:
            self.toggle_listening()
        else:
            super().keyPressEvent(event)
