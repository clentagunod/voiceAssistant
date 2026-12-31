"""Models: what can be downloaded, which ones are used, and what can be deleted."""

import shutil
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QScrollArea, QVBoxLayout, QWidget

from voiceassist.audio.gpu import graphics_card
from voiceassist.core.commands import CommandError
from voiceassist.model_list import (
    CHOSEN_BY,
    LANGUAGE,
    PART,
    SPEECH,
    VOICE,
    Model,
    as_size,
    models_for,
)
from voiceassist.models import ModelError, bytes_left, missing_models, own_voices
from voiceassist.paths import models_dir
from voiceassist.runtime import load_voice, parts_in_use, remove_model, use_model
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Downloader, Engine
from voiceassist.ui.notice import NoticeBar
from voiceassist.ui.orb import Mood
from voiceassist.ui.widgets import Page, button, confirm, label, restyle

_SECTIONS = (
    (SPEECH, "Understanding speech", "Whisper writes down what you say."),
    (VOICE, "The voice that answers", "Download one to listen to it."),
    (
        LANGUAGE,
        "AI for your own words",
        "Use selects Free wording. Choose a reply model in Settings.",
    ),
    (PART, "Other parts", "Only needed while Settings uses them."),
)
_SAMPLE = "Hello, this is how I sound. Slide five. You have ten minutes left."


class VoiceSample(QObject):
    """Lets a voice speak, on a background thread."""

    done = Signal(str)  # empty when successful, otherwise the problem

    def start(
        self, voice: str, get: Callable[[str], Any], speaker: str, text: str = _SAMPLE
    ) -> None:
        """`get` gives a saved setting, and `speaker` is the key of the one to use."""
        arguments = voice, get("voice.speed"), get("voice.volume"), speaker, text
        threading.Thread(target=self._work, args=arguments, name="sample", daemon=True).start()

    def _work(self, voice: str, speed: float, volume: float, speaker: str, text: str) -> None:
        try:
            load_voice(voice, lambda: speaker).say(text, speed, volume)
        except ConnectionError as error:
            self.done.emit(f"{error}.")
        except Exception as error:  # A sound card fails in many ways, and none may end the app.
            self.done.emit(f"This voice can't be played: {error}")
        else:
            self.done.emit("")


class ModelCard(QWidget):
    """One model, with what can be done with it right now."""

    changed = Signal(str, bool)  # what happened, and whether it is a problem
    downloading = Signal()  # It has begun, is further than before, or is being cancelled.
    downloaded = Signal(str)  # empty when successful or cancelled, otherwise the problem
    wanted = Signal()  # "Use" was pressed
    restart_wanted = Signal()

    def __init__(self, model: Model, database: Database, engine: Engine) -> None:
        super().__init__()
        self.model = model
        self._database = database
        self._engine = engine
        self._received: dict[str, int] = {}  # of each file, in KB
        self.is_downloading = False
        self.is_moving = False  # It has begun. Downloads take turns, so one may have to wait.
        self.downloader = Downloader()
        self.downloader.progress.connect(self._on_progress)
        self.downloader.done.connect(self._on_downloaded)
        self.sample = VoiceSample()
        self.sample.done.connect(self._on_sample_done)

        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.state = label(wrap=False)
        self.listen = button("Listen", self._listen)
        self.use = button("Use", self.wanted.emit)
        self.restart = button("Restart now", self.restart_wanted.emit)
        self.delete = button("Delete", self._delete, "danger")
        self.download = button("Download", self.start_download)
        self.cancel = button("Cancel", self._cancel)
        self.progress = QProgressBar()
        self.progress.setMaximum(model.size // 1024)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        texts.addWidget(label(model.name, "cardTitle"))
        size = f"{as_size(model.size)}. " if model.files else ""
        texts.addWidget(label(f"{size}{model.about}", "muted"))
        texts.addWidget(self.progress)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 10)
        row.addLayout(texts, stretch=1)
        row.addWidget(self.state)
        buttons = self.listen, self.use, self.restart, self.delete, self.download, self.cancel
        for each in buttons:
            each.setAccessibleName(f"{each.text()} {model.name}")
            row.addWidget(each)
        self.refresh()

    @property
    def is_here(self) -> bool:
        return not missing_models(models_dir(), self.model.key) if self.model.files else True

    def refresh(self) -> None:
        here = self.is_here
        used = self.model.key in parts_in_use(self._database)
        loaded = self.model.key in self._engine.models
        self.is_used = used and here
        replies_only = False
        ready = loaded
        if self.model.job == LANGUAGE:
            chosen = (
                self._database.get("language.enabled")
                and self._database.get("language.model") == self.model.key
            )
            replies_only = used and not chosen
            ready = loaded and (not chosen or self._engine.free_wording == self.model.key)
            self.use.setText("Use for Free wording" if replies_only else "Use")
            self.use.setAccessibleName(f"{self.use.text()} {self.model.name}")
        self.needs_restart = self.is_used and self._engine.is_running and not ready
        self.can_be_used = here and not used and self.model.job in CHOSEN_BY
        text = ""
        if used and not here:
            text = "" if self.is_downloading else "Needed"
        elif used:
            text = "In use after a restart" if self.needs_restart else "In use"
            if replies_only and not self.needs_restart:
                text = "In use for replies"
        elif loaded:
            text = "In use until a restart"
        self.state.setText(text)
        self.state.setVisible(bool(text))
        restyle(self.state, "good" if self.is_used else "muted")
        self.listen.setVisible(here and self.model.job == VOICE)
        self.use.setVisible(self.can_be_used or (here and replies_only))
        self.restart.setVisible(self.needs_restart)
        self.delete.setVisible(here and not (used or loaded) and bool(self.model.files))
        self.download.setVisible(not here and not self.is_downloading)
        if not here:
            self.download.setText(f"Download ({as_size(bytes_left(models_dir(), self.model.key))})")
        self.cancel.setVisible(self.is_downloading)
        self.progress.setVisible(self.is_downloading)

    # --- Download -----------------------------------------------------------------------

    def start_download(self) -> None:
        missing = missing_models(models_dir(), self.model.key)
        self._received = {f.path: f.size // 1024 for f in self.model.files if f not in missing}
        self.is_downloading = True
        self.progress.setValue(0)
        self.progress.setFormat("Waiting…")
        self.cancel.setEnabled(True)
        self.refresh()
        self.downloading.emit()
        self.downloader.start(self.model.key)

    def _on_progress(self, name: str, done: int, _total: int) -> None:
        self.is_moving = True
        self._received[name] = done
        self.progress.setValue(sum(self._received.values()))
        if self.cancel.isEnabled():
            self.progress.setFormat("%p%")
        self.downloading.emit()

    def _cancel(self) -> None:
        self.cancel.setEnabled(False)
        self.progress.setFormat("Cancelling…")
        self.downloading.emit()
        self.downloader.cancel()

    def _on_downloaded(self, problem: str) -> None:
        self.is_downloading = self.is_moving = False
        self._engine.models.discard(self.model.key)  # A running assistant started without it.
        self.downloaded.emit(problem)

    # --- The other buttons --------------------------------------------------------------

    def choose(self) -> None:
        """Use it from the next start on. Raises a ModelError if it is gone."""
        if self.model.files:
            use_model(self._database, self.model.key)
        else:
            self._database.set(CHOSEN_BY[self.model.job], self.model.key)

    def _delete(self) -> None:
        name, size = self.model.name, as_size(self.model.size)
        if not confirm(self, f"Delete {name}? You can download it again ({size}).", "Delete"):
            return
        try:
            remove_model(self._database, self.model.key)
        except ModelError as error:
            self.changed.emit(f"{error}.", True)
        else:
            self.changed.emit(f"Deleted {name}.", False)

    def _listen(self) -> None:
        self.listen.setEnabled(False)
        get = self._database.get
        self.sample.start(self.model.key, get, get("audio.speaker"))

    def _on_sample_done(self, problem: str) -> None:
        self.listen.setEnabled(True)
        if problem:
            self.changed.emit(problem, True)


class ModelsPage(Page):
    news = Signal(str, str)  # a title and a text, for whoever doesn't see the window right now

    def __init__(self, database: Database, engine: Engine) -> None:
        super().__init__(
            "Models",
            "Each one is downloaded once and then works offline. What is in use can't be deleted: "
            "choose another one first.",
        )
        self._database = database
        self._engine = engine
        self.cards: dict[str, ModelCard] = {}
        self._sections: dict[str, QVBoxLayout] = {}
        self.space = label(name="muted")
        self.body.addWidget(self.space)
        content = QWidget()
        content.setObjectName("scrollBody")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 16, 0)
        for job, title, intro in _SECTIONS:
            layout.addWidget(label(title, "section"))
            layout.addWidget(label(intro, "muted"))
            self._sections[job] = section = QVBoxLayout()
            layout.addLayout(section)
            for model in models_for(job):
                self._add_card(model)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        self.body.addWidget(scroll, stretch=1)
        self.message = label(name="muted")
        self.body.addWidget(self.message)
        self.notice = NoticeBar()  # The window shows it below all pages.
        self._about: ModelCard | None = None  # what the question or the problem there is about
        self._restarting: ModelCard | None = None  # The assistant is to start again for it.
        self._is_loading = False  # because of that
        engine.loading.connect(self._on_loading)
        engine.mood_changed.connect(self._on_mood)
        engine.failed.connect(self._on_failed)
        engine.finished.connect(self._on_finished)
        self.refresh()

    def _add_card(self, model: Model) -> None:
        card = ModelCard(model, self._database, self._engine)
        card.changed.connect(lambda *news: self._on_changed(card, *news))
        card.downloading.connect(self._show_downloads)
        card.downloaded.connect(lambda problem: self._after_download(card, problem))
        card.wanted.connect(lambda: self._use(card))
        card.restart_wanted.connect(lambda: self._restart(card))
        self.cards[model.key] = card
        self._sections[model.job].addWidget(card)

    def refresh(self) -> None:
        self._say("")
        self._refresh_cards()

    def _refresh_cards(self) -> None:
        self._find_own_voices()
        for card in self.cards.values():
            card.refresh()
        gpu = self.cards["gpu"]
        gpu.setVisible(gpu.is_here or bool(graphics_card()))
        folder = models_dir()
        taken = sum(file.stat().st_size for file in folder.rglob("*") if file.is_file())
        free = shutil.disk_usage(folder).free if folder.is_dir() else 0
        self.space.setText(f"They take {as_size(taken)} now. {as_size(free)} is free on this disk.")

    def _find_own_voices(self) -> None:
        own = own_voices(models_dir())
        for key in [key for key, card in self.cards.items() if not card.model.files]:
            if key not in own:
                self.cards.pop(key).deleteLater()
        for key in own:
            if key not in self.cards:
                self._add_card(Model(key, VOICE, key, "Your own voice file.", ()))

    def _on_changed(self, card: ModelCard, message: str, is_problem: bool) -> None:
        self._say(message, "error" if is_problem else "muted")
        self._refresh_cards()
        if card is self._about and not card.is_here:  # It was deleted.
            self.notice.clear()

    def _say(self, text: str, name: str = "muted") -> None:
        restyle(self.message, name)
        self.message.setText(text)

    # --- What the bar shows ---------------------------------------------------------------

    def _show_downloads(self) -> None:
        """Follow the one that is moving. A question stays, unless its model is on the way again."""
        if self.notice.stays and not (self._about and self._about.is_downloading):
            return
        running = [card for card in self.cards.values() if card.is_downloading]
        if not running:
            self.notice.clear()
            return
        card = next((card for card in running if card.is_moving), running[0])
        self.notice.follow(f"Downloading {card.model.name}", card.progress, card.cancel)

    def _after_download(self, card: ModelCard, problem: str) -> None:
        self._refresh_cards()
        if problem:
            self._about = card
            self.notice.explain(problem, "Try again", card.start_download)
            self.news.emit("Download failed", problem)
        elif card.is_here:
            self._offer(card)
            self.news.emit("Download finished", self.notice.text.text())
        else:  # It was cancelled.
            self._show_downloads()

    def _offer(self, card: ModelCard) -> None:
        """Say that it is here, and ask for what is left to do before it is used."""
        name, self._about = card.model.name, card
        if card.needs_restart or (card.can_be_used and self._engine.is_running):
            self.notice.ask(
                f"{name} is ready. The assistant has to restart to use it, which takes a few "
                "seconds.",
                "Restart now",
                lambda: self._restart(card),
            )
        elif card.can_be_used:
            self.notice.ask(f"{name} is ready.", "Use it", lambda: self._use(card))
        else:
            self.notice.tell(f"{name} is in use now." if card.is_used else f"{name} is ready.")

    def _offer_again(self) -> None:
        """The assistant was started or turned off, so there may be something else left to do."""
        if self.notice.stays and self._about and self._about.is_here:
            self._offer(self._about)

    def _use(self, card: ModelCard) -> None:
        if not self._choose(card):
            return
        if self._restarting and not self._is_loading:  # It is about to restart anyway.
            self._wait_for_restart(card)
        else:
            self._offer(card)

    def _choose(self, card: ModelCard) -> bool:
        problem = ""
        try:
            card.choose()
        except ModelError as error:
            problem = f"{error}."
        self._refresh_cards()
        if problem:
            self._about = card
            self.notice.explain(problem)
        return not problem

    # --- Starting again -------------------------------------------------------------------

    def _restart(self, card: ModelCard) -> None:
        """Use it now. A timer, and whatever else would end by that, is finished first."""
        if card.can_be_used and not self._choose(card):
            return
        if not card.needs_restart:  # It was turned off, or started again, just before the click.
            self._offer(card)
            return
        try:
            self._engine.restart()
        except CommandError as error:
            self._about = card
            problem = "The assistant can't restart, because your own commands can't be used."
            self.notice.explain(f"{problem} {error}", "Try again", lambda: self._restart(card))
        else:
            self._wait_for_restart(card)

    def _wait_for_restart(self, card: ModelCard) -> None:
        self._about, self._restarting, self._is_loading = None, card, False
        self.notice.tell(
            "The assistant restarts as soon as it is free. It finishes a timer, a dictation or a "
            "recording first.",
            stays=True,
        )

    def _on_loading(self) -> None:
        self._refresh_cards()
        if self._restarting:
            self._is_loading = True
            self.notice.tell(f"Restarting to use {self._restarting.model.name}…", stays=True)
        else:
            self._offer_again()

    def _on_mood(self, mood: Mood) -> None:
        if self._is_loading and mood.is_on:  # It listens again, or sleeps again.
            self._end_restart()

    def _on_failed(self, message: str) -> None:
        if self._is_loading:
            self._restarting, self._is_loading = None, False
            self.notice.explain(f"The assistant could not restart. {message}")

    def _on_finished(self) -> None:
        self._refresh_cards()
        if self._restarting:  # It was turned off instead.
            self._end_restart()
        else:
            self._offer_again()

    def _end_restart(self) -> None:
        card, self._restarting, self._is_loading = self._restarting, None, False
        self._offer(card)
