"""Optional parts that are downloaded from Settings, only by those who want them."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from voiceassist.audio.gpu import graphics_card
from voiceassist.model_list import as_size, find_model
from voiceassist.models import missing_models
from voiceassist.paths import models_dir
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Downloader
from voiceassist.ui.widgets import button, label


class ExtraDownload(QWidget):
    """A download button with its progress. It hides itself once the part is here."""

    finished = Signal()

    def __init__(self, part: str, text: str) -> None:
        super().__init__()
        self._part = part
        self.downloader = Downloader()
        self.downloader.progress.connect(self._on_progress)
        self.downloader.done.connect(self._on_done)
        self.button = button(text, self._start, "primary")
        self.progress = QProgressBar()
        self.progress.hide()
        self.problem = label(name="error")
        self.problem.hide()
        row = QHBoxLayout()
        row.addWidget(self.button)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.progress)
        layout.addLayout(row)
        layout.addWidget(self.problem)

    def offer(self, part: str, text: str) -> None:
        """Offer something else from now on."""
        self._part = part
        self.button.setText(text)

    @property
    def is_needed(self) -> bool:
        return bool(missing_models(models_dir(), self._part))

    def refresh(self) -> None:
        self.setVisible(self.is_needed)

    def _start(self) -> None:
        self.button.setEnabled(False)
        self.problem.hide()
        self.progress.setValue(0)
        self.progress.show()
        self.downloader.start(self._part)

    def _on_progress(self, _name: str, done: int, total: int) -> None:
        self.progress.setMaximum(total)
        self.progress.setValue(done)

    def _on_done(self, problem: str) -> None:
        self.button.setEnabled(True)
        self.progress.hide()
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.refresh()
        self.finished.emit()


class GpuPanel(QWidget):
    """Says whether this computer can use Hardware, and offers what is missing."""

    def __init__(self) -> None:
        super().__init__()
        self.message = label(name="muted")
        self.download = ExtraDownload("gpu", "Download the library for it (581 MB)")
        self.download.finished.connect(self.refresh)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.message)
        layout.addWidget(self.download)
        self.refresh()

    def refresh(self) -> None:
        card = graphics_card()
        self.download.refresh()
        if not card:
            self.download.hide()
            text = "No NVIDIA graphics card was found, so only Software works on this computer."
        elif self.download.is_needed:
            text = f"Found: {card}. Hardware needs one download first."
        else:
            text = f"Ready: {card}."
        self.message.setText(text)


class LanguagePanel(QWidget):
    """Offers the model for free wording or for replies."""

    def __init__(self, database: Database, key: str = "language.model") -> None:
        super().__init__()
        self._database = database
        self._key = key
        self.message = label(name="muted")
        self.download = ExtraDownload("", "")
        self.download.finished.connect(self.refresh)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.message)
        layout.addWidget(self.download)
        self.refresh()

    def refresh(self) -> None:
        self.show_model(self._database.get(self._key))

    def show_model(self, key: str) -> None:
        model = find_model(key)
        self.download.offer(model.key, f"Download {model.name} ({as_size(model.size)})")
        self.download.refresh()
        if self.download.is_needed:
            text = f"{model.name} needs one download first. After that it works offline."
        else:
            text = f"Ready: {model.name}. {model.about} Others are on the Models page."
        self.message.setText(text)
