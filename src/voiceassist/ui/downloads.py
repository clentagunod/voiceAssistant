"""Optional parts that are downloaded from Settings, only by those who want them."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from voiceassist.audio.gpu import graphics_card
from voiceassist.models import missing_models
from voiceassist.paths import models_dir
from voiceassist.ui.engine import Downloader
from voiceassist.ui.widgets import button, label


class ExtraDownload(QWidget):
    """A download button with its progress. It hides itself once the part is here."""

    finished = Signal()

    def __init__(self, extra: str, text: str) -> None:
        super().__init__()
        self._extra = extra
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

    @property
    def is_needed(self) -> bool:
        return bool(missing_models(models_dir(), self._extra))

    def refresh(self) -> None:
        self.setVisible(self.is_needed)

    def _start(self) -> None:
        self.button.setEnabled(False)
        self.problem.hide()
        self.progress.setValue(0)
        self.progress.show()
        self.downloader.start(self._extra)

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
    """Says whether the AI model for free wording is here, and offers to download it."""

    def __init__(self) -> None:
        super().__init__()
        self.message = label(name="muted")
        self.download = ExtraDownload("language", "Download the AI model (1.3 GB)")
        self.download.finished.connect(self.refresh)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.message)
        layout.addWidget(self.download)
        self.refresh()

    def refresh(self) -> None:
        self.download.refresh()
        if self.download.is_needed:
            text = "This needs one download first. After that it works offline."
        else:
            text = (
                "Ready: Qwen3.5 2B. With Hardware it takes about 0.3 seconds per sentence and "
                "1.5 GB of the graphics card's memory. With Software it takes about 1.5 seconds, "
                "and the first minute after each start to get ready."
            )
        self.message.setText(text)
