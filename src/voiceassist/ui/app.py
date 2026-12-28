"""The main window."""

import contextlib
import sys

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QScreen, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from voiceassist import autostart
from voiceassist.actions.display import Board, Caption, Countdown, Marks, NoiseMeter
from voiceassist.core.assistant import Outcome, SettingsChanged, State
from voiceassist.core.commands import CommandError
from voiceassist.paths import database_path
from voiceassist.runtime import missing_for_start, open_database, own_commands
from voiceassist.storage.database import Database
from voiceassist.ui.actions import ActionsPage
from voiceassist.ui.apps import AppsPage
from voiceassist.ui.commands import CommandsPage
from voiceassist.ui.engine import Engine
from voiceassist.ui.files import FilesPage
from voiceassist.ui.floating import FloatingCircle
from voiceassist.ui.history import HistoryPage
from voiceassist.ui.home import HomePage
from voiceassist.ui.icons import icon
from voiceassist.ui.models import ModelsPage
from voiceassist.ui.only_one import OnlyOne
from voiceassist.ui.orb import Mood
from voiceassist.ui.organizer import OrganizerPage
from voiceassist.ui.overlay import BoardWindow, Numbers
from voiceassist.ui.projector import CaptionWindow, CountdownWindow, NoiseWindow, class_screen
from voiceassist.ui.settings import SettingsPage
from voiceassist.ui.theme import ON_NAVY, apply_theme
from voiceassist.ui.tray import TrayIcon
from voiceassist.ui.widgets import Page, label

_CLOSE_WAIT_SECONDS = 5
_UNTIL_CLOSED = 0  # for a message next to the clock


class MainWindow(QMainWindow):
    closed = Signal()

    def __init__(self, database: Database) -> None:
        super().__init__()
        self._database = database
        self.engine = Engine(database)
        self.setWindowTitle("Voice Assistant")
        self.resize(980, 680)
        self.setMinimumSize(860, 560)

        self.home = HomePage(database, self.engine)
        self.home.shrink_requested.connect(self.shrink)
        self.commands = CommandsPage(database, self._apply_changes)
        self.actions = ActionsPage(database, self._apply_changes, self.commands.add_command)
        self.files = FilesPage(database, self.engine, self._apply_changes)
        self.apps = AppsPage(database, self.engine, self._apply_changes)
        self.organizer = OrganizerPage(database, self.engine, self._apply_changes)
        self.models = ModelsPage(database, self.engine)
        self.settings = SettingsPage(database, self.engine, self._apply_changes)
        self.history = HistoryPage(database)
        pages: list[tuple[str, Page]] = [
            ("Home", self.home),
            ("Commands", self.commands),
            ("Actions", self.actions),
            ("Files", self.files),
            ("Apps", self.apps),
            ("Organizer", self.organizer),
            ("Models", self.models),
            ("Settings", self.settings),
            ("History", self.history),
        ]
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setIconSize(QSize(20, 20))
        self.stack = QStackedWidget()
        for name, page in pages:
            self.sidebar.addItem(QListWidgetItem(icon(name.lower(), ON_NAVY, "#ffffff"), name))
            self.stack.addWidget(page)
        self.sidebar.currentRowChanged.connect(self._show_page)
        self.sidebar.setCurrentRow(0)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_side())
        content = QVBoxLayout()
        content.setSpacing(0)
        content.addWidget(self.stack, stretch=1)
        content.addWidget(self.models.notice)  # below the pages, so that nothing on them moves
        layout.addLayout(content, stretch=1)
        self.setCentralWidget(central)

        self.circle = FloatingCircle(lambda: self.engine.level)
        self.circle.set_mood(self.engine.mood)
        self.engine.mood_changed.connect(self.circle.set_mood)
        self.circle.opened.connect(self.restore)
        self.circle.dropped.connect(self._remember_circle)
        self.numbers = Numbers()
        self.board = BoardWindow(self._class_screen)
        self.countdown = CountdownWindow(self._class_screen)
        self.noise = NoiseWindow(
            self._class_screen, self._noise, lambda: database.get("noise.limit")
        )
        self.captions = CaptionWindow(self._class_screen)
        self.engine.event.connect(self._draw)
        self.tray = TrayIcon()
        self.engine.mood_changed.connect(self.tray.set_mood)
        for source in (self.circle, self.tray):
            source.toggled_listening.connect(self.home.toggle_listening)
            source.turned_off.connect(self.home.stop_listening)
            source.quit_requested.connect(self.quit)
        self.tray.opened.connect(self.restore)
        self.models.news.connect(self._tell_outside)
        self.tray.show()
        self.stays_when_closed = False  # also if the settings say nothing about it
        self._is_quitting = False
        QShortcut(QKeySequence("Ctrl+M"), self, self.shrink)

    def _build_side(self) -> QWidget:
        side = QWidget()
        side.setObjectName("sidebarFrame")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        side.setFixedWidth(196)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(label("Voice Assistant", "brand", wrap=False))
        layout.addWidget(self.sidebar, stretch=1)
        return side

    def shrink(self) -> None:
        """Hide the window and keep working as a small circle."""
        self.circle.place(self._database.get("window.circle"))
        self.circle.show()
        self.hide()

    def restore(self) -> None:
        self.circle.hide()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def _draw(self, event: object) -> None:
        """Show what belongs on the screen itself, over all windows."""
        if isinstance(event, Marks):
            self.numbers.show_marks(event)
        elif isinstance(event, Board):
            self.board.show_board(event)
        elif isinstance(event, Countdown):
            self.countdown.show_countdown(event)
        elif isinstance(event, NoiseMeter):
            self.noise.show_meter(event.is_shown)
        elif isinstance(event, Caption):
            self.captions.show_caption(event)
        elif isinstance(event, Outcome) and event.kind == "reminder":
            self.tray.showMessage("Reminder", event.message, msecs=_UNTIL_CLOSED)
        elif isinstance(event, SettingsChanged):
            self._update_live_words()
        elif event is State.STOPPED:
            self._clear_screen()

    def _tell_outside(self, title: str, text: str) -> None:
        """Next to the clock, unless a window of this app is in front and shows it anyway."""
        if QApplication.activeWindow() is None:
            self.tray.showMessage(title, text)

    def _clear_screen(self) -> None:
        for shown in (self.numbers, self.board, self.countdown, self.noise, self.captions):
            shown.hide()

    def _noise(self) -> float | None:
        return None if self.engine.mood is Mood.SPEAKING else self.engine.level

    def _class_screen(self) -> QScreen:
        return class_screen(self._database.get("window.projector") == "second")

    def _remember_circle(self, position: QPoint) -> None:
        self._database.set("window.circle", f"{position.x()},{position.y()}")

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.stack.currentWidget().refresh()
        self._update_live_words()

    def _update_live_words(self) -> None:
        """Whisper works harder for live words, so only ask for them when they can be seen."""
        visible = self.isVisible() and not self.isMinimized() and self.stack.currentIndex() == 0
        self.engine.set_live_words(visible and self._database.get("window.live_words"))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self._update_live_words()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self._update_live_words()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._update_live_words()

    def _apply_changes(self, starts_again: bool = False) -> None:
        """Use edited commands, lists and settings right away if already listening."""
        self._update_live_words()
        # The pages already explain what is wrong with the commands.
        with contextlib.suppress(CommandError):
            self.engine.reload(own_commands(), starts_again)

    def quit(self) -> None:
        self._is_quitting = True
        self.close()

    def _can_stay(self) -> bool:
        wanted = self.stays_when_closed or self._database.get("window.stay")
        return wanted and not self._is_quitting and self.tray.isSystemTrayAvailable()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._can_stay():
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "Still here", "A click on the icon next to the clock opens me again."
            )
            return
        self.circle.hide()
        self.tray.hide()
        self._clear_screen()
        self.engine.stop(wait_seconds=_CLOSE_WAIT_SECONDS)
        self.home.close_down()
        super().closeEvent(event)
        self.closed.emit()


def run_gui(background: bool = False) -> int:
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Voice Assistant")
    only_one = OnlyOne(str(database_path()))
    if not only_one.is_first(b"" if background else b"show"):
        return 0  # Two of them would carry out every command twice.
    apply_theme(app)
    database = open_database()
    database.set("window.autostart", autostart.is_on())  # It can be changed elsewhere too.
    window = MainWindow(database)
    only_one.called.connect(window.restore)
    # Closing a menu or dialog while the window is hidden must not end the app.
    app.setQuitOnLastWindowClosed(False)
    window.closed.connect(app.quit)
    if background and not missing_for_start(database):
        window.stays_when_closed = True
        window.engine.start(asleep=True)
    else:
        window.show()
    code = app.exec()
    only_one.close()
    if window.engine.has_stopped:
        database.close()
    return code
