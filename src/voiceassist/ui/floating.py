"""The small circle that stays on screen while the window is hidden."""

import re

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication, QMenu

from voiceassist.ui import theme
from voiceassist.ui.orb import Mood, Orb
from voiceassist.ui.tray import fill_menu
from voiceassist.ui.widgets import cover_everything

DIAMETER = 84
_MARGIN = 24
_STAY_ON_TOP_MS = 1000


class FloatingCircle(Orb):
    opened = Signal()  # clicked without dragging
    dropped = Signal(QPoint)  # moved to a new place
    toggled_listening = Signal()
    turned_off = Signal()
    quit_requested = Signal()

    def __init__(self, level) -> None:
        super().__init__(level)
        cover_everything(self)
        self.setFixedSize(DIAMETER, DIAMETER)
        # Cut to shape instead of see-through, so it also works without desktop effects.
        self.setMask(QRegion(self.rect(), QRegion.RegionType.Ellipse))
        self._grabbed: QPoint | None = None
        self._dragged = False
        self._menu_open = False
        self._raiser = QTimer(self)
        self._raiser.setInterval(_STAY_ON_TOP_MS)
        self._raiser.timeout.connect(self._stay_on_top)
        self._describe()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(DIAMETER, DIAMETER)

    def set_mood(self, mood: Mood) -> None:
        super().set_mood(mood)
        self._describe()

    def place(self, saved: str) -> None:
        """Go to the saved "x,y" position, or a corner if that is no longer on a screen."""
        if match := re.fullmatch(r"(-?\d{1,5}),(-?\d{1,5})", saved):
            wanted = QRect(int(match[1]), int(match[2]), DIAMETER, DIAMETER)
            for screen in QGuiApplication.screens():
                if screen.geometry().intersects(wanted):
                    self.move(_inside(wanted, screen.geometry()))
                    return
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(
            area.right() - DIAMETER - _MARGIN,
            area.bottom() - DIAMETER - _MARGIN,
        )

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self._raiser.start()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self._raiser.stop()
        self._grabbed = None

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton:
            self._grabbed = event.globalPosition().toPoint()
            self._start = self.pos()
            self._dragged = False

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._grabbed is None:
            return
        distance = event.globalPosition().toPoint() - self._grabbed
        if distance.manhattanLength() >= QApplication.startDragDistance():
            self._dragged = True
        if self._dragged:
            self.move(self._start + distance)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() != Qt.MouseButton.LeftButton or self._grabbed is None:
            return
        self._grabbed = None
        if not self._dragged:
            self.opened.emit()
            return
        screen = QGuiApplication.screenAt(self.geometry().center()) or self.screen()
        self.move(_inside(self.geometry(), screen.geometry()))
        self.dropped.emit(self.pos())

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        menu = self.build_menu()
        self._menu_open = True
        menu.exec(event.globalPos())
        self._menu_open = False
        menu.deleteLater()

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        fill_menu(menu, self, self.mood)
        return menu

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(theme.CIRCLE_RIM))
        center = QPointF(self.rect().center()) + QPointF(0.5, 0.5)
        painter.setBrush(QColor(theme.NAVY))
        # The rim keeps it visible on dark slides, the navy body on light ones.
        painter.setPen(QPen(QColor(theme.CIRCLE_RIM), 1))
        painter.drawEllipse(QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5))
        self.draw(painter, center, DIAMETER * 0.96)

    def _describe(self) -> None:
        self.setToolTip(f"{self.mood.value.label}. Click to open, drag to move.")

    def _stay_on_top(self) -> None:
        if not self._menu_open:
            self.raise_()


def _inside(shape: QRect, area: QRect) -> QPoint:
    """The nearest position where the whole shape is on screen."""
    return QPoint(
        max(area.left(), min(shape.x(), area.right() - shape.width() + 1)),
        max(area.top(), min(shape.y(), area.bottom() - shape.height() + 1)),
    )
