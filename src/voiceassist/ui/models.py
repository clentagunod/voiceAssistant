"""Models: what can be downloaded, which ones are used, and what can be deleted."""

import shutil
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QScrollArea, QVBoxLayout, QWidget

from voiceassist.audio.gpu import graphics_card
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
from voiceassist.ui.widgets import Page, button, confirm, label, restyle

_SECTIONS = (
    (SPEECH, "Understanding speech", "Whisper writes down what you say."),
    (VOICE, "The voice that answers", "Download one to listen to it."),
    (LANGUAGE, "AI for your own words", "It also answers questions and writes summaries."),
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

    def __init__(self, model: Model, database: Database, engine: Engine) -> None:
        super().__init__()
        self.model = model
        self._database = database
        self._engine = engine
        self._received: dict[str, int] = {}  # of each file, in KB
        self.is_downloading = False
        self.downloader = Downloader()
        self.downloader.progress.connect(self._on_progress)
        self.downloader.done.connect(self._on_downloaded)
        self.sample = VoiceSample()
        self.sample.done.connect(self._on_sample_done)

        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.state = label(wrap=False)
        self.listen = button("Listen", self._listen)
        self.use = button("Use", self._use)
        self.delete = button("Delete", self._delete, "danger")
        self.download = button("Download", self._download)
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
        for each in (self.listen, self.use, self.delete, self.download, self.cancel):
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
        text = ""
        if used and not here:
            text = "" if self.is_downloading else "Needed"
        elif used:
            text = "In use" if loaded or not self._engine.is_running else "In use after a restart"
        elif loaded:
            text = "In use until a restart"
        self.state.setText(text)
        self.state.setVisible(bool(text))
        restyle(self.state, "good" if used and here else "muted")
        is_mine = here and not used
        self.listen.setVisible(here and self.model.job == VOICE)
        self.use.setVisible(is_mine and self.model.job in CHOSEN_BY)
        self.delete.setVisible(is_mine and not loaded and bool(self.model.files))
        self.download.setVisible(not here and not self.is_downloading)
        if not here:
            self.download.setText(f"Download ({as_size(bytes_left(models_dir(), self.model.key))})")
        self.cancel.setVisible(self.is_downloading)
        self.progress.setVisible(self.is_downloading)

    # --- Download -----------------------------------------------------------------------

    def _download(self) -> None:
        missing = missing_models(models_dir(), self.model.key)
        self._received = {f.path: f.size // 1024 for f in self.model.files if f not in missing}
        self.is_downloading = True
        self.progress.setValue(0)
        self.progress.setFormat("Waiting…")
        self.cancel.setEnabled(True)
        self.refresh()
        self.downloader.start(self.model.key)

    def _on_progress(self, name: str, done: int, _total: int) -> None:
        self._received[name] = done
        self.progress.setValue(sum(self._received.values()))
        if self.cancel.isEnabled():
            self.progress.setFormat("%p%")

    def _cancel(self) -> None:
        self.cancel.setEnabled(False)
        self.progress.setFormat("Cancelling…")
        self.downloader.cancel()

    def _on_downloaded(self, problem: str) -> None:
        self.is_downloading = False
        done = f"{self.model.name} is ready." if self.is_here else ""
        self.changed.emit(problem or done, bool(problem))

    # --- The other buttons --------------------------------------------------------------

    def _use(self) -> None:
        name = self.model.name
        try:
            if self.model.files:
                use_model(self._database, self.model.key)
            else:
                self._database.set(CHOSEN_BY[self.model.job], self.model.key)
        except ModelError as error:
            self.changed.emit(f"{error}.", True)
        else:
            now = f"{name} is in use now."
            later = f"To use {name}, turn the assistant off and start it again."
            self.changed.emit(later if self._engine.is_running else now, False)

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
        engine.loading.connect(self._refresh_cards)
        engine.finished.connect(self._refresh_cards)
        self.refresh()

    def _add_card(self, model: Model) -> None:
        card = ModelCard(model, self._database, self._engine)
        card.changed.connect(self._on_changed)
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

    def _on_changed(self, message: str, is_problem: bool) -> None:
        self._say(message, "error" if is_problem else "muted")
        self._refresh_cards()

    def _say(self, text: str, name: str = "muted") -> None:
        restyle(self.message, name)
        self.message.setText(text)
