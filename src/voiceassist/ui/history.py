"""History: what was heard, what the assistant did about it, and a log file with all details."""

from datetime import date
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QHeaderView

from voiceassist.storage.database import Database
from voiceassist.storage.log import OUTCOMES, speaker, write_log
from voiceassist.ui.widgets import Page, button, confirm, fill, label, restyle, table

_SHOWN = 200
_HEADERS = ["Time", "Who", "Heard", "Phrase", "Match", "Result", "Reply"]
_FORMATS = "Table for LibreOffice Calc or Excel (*.csv);;Text (*.txt);;Data (*.json)"


class HistoryPage(Page):
    def __init__(self, database: Database) -> None:
        super().__init__(
            "History",
            "Only commands given to the assistant are saved, on this computer. "
            "If one was misheard, add what it heard as another phrase on the Commands page.",
        )
        self._database = database
        self.table = table(_HEADERS, stretch=2)
        for column in (3, 6):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.Stretch
            )
        self.body.addWidget(self.table, stretch=1)
        self.empty = label("No commands yet.", "muted")
        self.body.addWidget(self.empty)
        self.message = label(name="muted")
        self.body.addWidget(self.message)
        row = QHBoxLayout()
        self.download = button("Download log", self._download, "primary")
        self.download.setToolTip("Save the whole history to a file, with every detail")
        self.clear = button("Delete history", self._clear, "danger")
        row.addWidget(self.download)
        row.addStretch()
        row.addWidget(self.clear)
        self.body.addLayout(row)

    def refresh(self) -> None:
        entries = self._database.history(_SHOWN)
        fill(
            self.table,
            [
                [
                    e.at,
                    speaker(e),
                    e.heard,
                    e.phrase,
                    f"{e.score:.0%}",
                    OUTCOMES.get(e.outcome, e.outcome),
                    e.reply,
                ]
                for e in entries
            ],
        )
        self.empty.setVisible(not entries)
        self.table.setVisible(bool(entries))
        self._say("")
        for widget in (self.clear, self.download):
            widget.setEnabled(bool(entries))

    def _download(self) -> None:
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        suggested = Path(folder) / f"voice-assistant-log-{date.today():%Y-%m-%d}.csv"
        chosen, kind = QFileDialog.getSaveFileName(self, "Download log", str(suggested), _FORMATS)
        if not chosen:
            return
        path = Path(chosen)
        if not path.suffix:
            path = path.with_suffix(kind[kind.index("*") + 1 : -1])
        try:
            self._say(write_log(path, self._database.history(-1)))
        except OSError as error:
            self._say(f"Not saved: {error.strerror or error}", "error")

    def _clear(self) -> None:
        if confirm(self, "Delete all saved commands?", "Delete history"):
            self._database.clear_history()
            self.refresh()

    def _say(self, text: str, name: str = "muted") -> None:
        restyle(self.message, name)
        self.message.setText(text)
        self.message.setVisible(bool(text))
