"""The bar below all pages: a download that is running, and what can be done after it."""

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QPushButton, QWidget

from voiceassist.ui.widgets import button, label, restyle

_KEEP_MS = 7000

Step = Callable[[], None]


class NoticeBar(QWidget):
    """Shows one thing at a time, and hides itself when there is nothing to show."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("notice")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.stays = False  # until a button is pressed. A running download must not replace it.
        self._on_yes: Step = self.clear
        self._on_no: Step = self.clear
        self.text = label()
        self.progress = QProgressBar()
        self.yes = button("", lambda: self._press(self._on_yes), "primary")
        self.no = button("", lambda: self._press(self._on_no))
        row = QHBoxLayout(self)
        row.setContentsMargins(28, 10, 28, 10)
        row.setSpacing(10)
        row.addWidget(self.text, stretch=1)
        row.addWidget(self.progress, stretch=1)
        row.addWidget(self.yes)
        row.addWidget(self.no)
        self._until_hidden = QTimer(self)
        self._until_hidden.setSingleShot(True)
        self._until_hidden.timeout.connect(self.clear)
        self.hide()

    def follow(self, text: str, progress: QProgressBar, cancel: QPushButton) -> None:
        """Show how far another progress bar is. Cancel presses that other button."""
        self.progress.setMaximum(progress.maximum())
        self.progress.setValue(progress.value())
        self.progress.setFormat(progress.format())
        self._show(text, no="Cancel", on_no=cancel.click, has_progress=True)
        self.no.setEnabled(cancel.isEnabled())

    def ask(self, text: str, yes: str, on_yes: Step, no: str = "Later") -> None:
        self._show(text, yes, on_yes, no)
        self.stays = True

    def explain(self, problem: str, yes: str = "", on_yes: Step | None = None) -> None:
        """Say what went wrong and, if there is a button for it, what can be done about it."""
        self._show(problem, yes, on_yes, "Close", look="error")
        self.stays = True

    def tell(self, text: str, stays: bool = False) -> None:
        """Say something that needs no answer. Unless it `stays`, it goes away by itself."""
        self._show(text, no="Close")
        self.stays = stays
        if not stays:
            self._until_hidden.start(_KEEP_MS)

    def clear(self) -> None:
        self.stays = False
        self._until_hidden.stop()
        self.hide()

    def _show(
        self,
        text: str,
        yes: str = "",
        on_yes: Step | None = None,
        no: str = "",
        on_no: Step | None = None,
        look: str = "",
        has_progress: bool = False,
    ) -> None:
        self.stays = False
        self._until_hidden.stop()
        self._on_yes, self._on_no = on_yes or self.clear, on_no or self.clear
        for each, words in ((self.yes, yes), (self.no, no)):
            each.setText(words)
            each.setVisible(bool(words))
            each.setEnabled(True)
        self.progress.setVisible(has_progress)
        restyle(self.text, look)
        self.text.setText(text)
        self.show()

    def _press(self, step: Step) -> None:
        self.clear()
        step()
