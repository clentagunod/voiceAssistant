"""Small building blocks shared by the pages."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


def label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    result = QLabel(text)
    result.setObjectName(name)
    result.setWordWrap(wrap)
    result.setIndent(0)
    # Speech, names and file names are shown as they are, never as HTML.
    result.setTextFormat(Qt.TextFormat.PlainText)
    return result


def restyle(widget: QWidget, name: str) -> None:
    """Give a widget another look from the theme, such as "error" instead of "muted"."""
    widget.setObjectName(name)
    widget.style().polish(widget)


def button(text: str, on_click, name: str = "") -> QPushButton:
    result = QPushButton(text)
    result.setObjectName(name)
    result.clicked.connect(lambda: on_click())
    return result


def table(headers: list[str], stretch: int) -> QTableWidget:
    result = QTableWidget(0, len(headers))
    result.setHorizontalHeaderLabels(headers)
    result.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    style_table(result)
    result.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header = result.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return result


def style_table(view: QTableView) -> None:
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setShowGrid(False)
    view.verticalHeader().hide()
    header = view.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setHighlightSections(False)


def fill(widget: QTableWidget, rows: list[list[str]]) -> None:
    widget.setRowCount(len(rows))
    for y, row in enumerate(rows):
        for x, text in enumerate(row):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            widget.setItem(y, x, item)


def cover_everything(widget: QWidget, *more: Qt.WindowType) -> None:
    """Make it a window of its own that nothing covers and that never takes the keyboard.

    A full-screen slideshow covers even "always on top" windows, unless the window manager is
    bypassed and the window is raised again after the slideshow opens.
    """
    flags = (
        Qt.WindowType.Tool
        | Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.WindowStaysOnTopHint
        | Qt.WindowType.X11BypassWindowManagerHint
    )
    for flag in more:
        flags |= flag
    widget.setWindowFlags(flags)
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    widget.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
    widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    widget.setWindowTitle("Voice Assistant")


def confirm(parent: QWidget, question: str, action: str, other: str = "Keep") -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(question)
    yes = box.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(other, QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is yes


def choose_files(parent: QWidget, title: str, kinds: str = "") -> list[str]:
    """Ask for files that exist. `kinds` is a filter such as "Pictures (*.png *.jpg)"."""
    filters = f"{kinds};;All files (*)" if kinds else ""
    return QFileDialog.getOpenFileNames(parent, title, str(Path.home()), filters)[0]


def choose_folder(parent: QWidget, title: str) -> str:
    return QFileDialog.getExistingDirectory(parent, title, str(Path.home()))


class NoScroll:
    """Scrolling the page must not change a value the mouse happens to pass over."""

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt's name
        event.ignore()


class ComboBox(NoScroll, QComboBox):
    """Every item has a value (its data) that is saved, and a text that people read."""

    def choose(self, value: str, text: str = "") -> None:
        """Select a value. One that is not in the list, such as a lost device, is added."""
        if self.findData(value) < 0:
            self.addItem(text or value, value)
        self.setCurrentIndex(self.findData(value))


class SearchBox(ComboBox):
    """For lists that are too long to scroll through: type a part of the name."""

    def __init__(self, hint: str = "Type a part of its name") -> None:
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.lineEdit().setPlaceholderText(hint)

    def chosen(self) -> str:
        """The value for what was typed, or "" if that is not on the list."""
        index = self.findText(self.currentText(), Qt.MatchFlag.MatchFixedString)
        return self.itemData(index) or ""


class PathField(QWidget):
    """A place for a path, with buttons to choose it."""

    def __init__(self, *buttons: tuple[str, Callable[[], str]]) -> None:
        super().__init__()
        self.edit = QLineEdit()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, stretch=1)
        for text, choose in buttons:
            row.addWidget(button(text, lambda choose=choose: self._fill(choose())))

    def text(self) -> str:
        return self.edit.text().strip()

    def _fill(self, path: str) -> None:
        if path:
            self.edit.setText(path)


class FormDialog(QDialog):
    """Fields with a save button. Stays open with an explanation until everything is valid."""

    def __init__(self, parent: QWidget, title: str, save: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        self.form = QFormLayout()
        self.form.setSpacing(12)
        self.problem = label(name="error")
        self.problem.hide()
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(button("Cancel", self.reject))
        self.save = button(save, self._try_to_save, "primary")
        self.save.setDefault(True)
        buttons.addWidget(self.save)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        layout.addLayout(self.form)
        layout.addWidget(self.problem)
        layout.addLayout(buttons)

    def check(self) -> str:
        """What is wrong with the fields, or "" if they can be saved."""
        return ""

    def explain(self, problem: str) -> None:
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))

    def _try_to_save(self) -> None:
        problem = self.check()
        self.explain(problem)
        if not problem:
            self.accept()


class Page(QWidget):
    """A titled page. refresh() runs each time it is shown."""

    def __init__(self, title: str = "", intro: str = "") -> None:
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(28, 24, 28, 24)
        self.body.setSpacing(12)
        if title:
            self.body.addWidget(label(title, "title"))
        if intro:
            self.body.addWidget(label(intro, "muted"))

    def refresh(self) -> None:
        """Reload what the page shows."""
