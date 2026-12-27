"""The icon next to the clock. It stays there while the window is closed."""

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from voiceassist.ui.icons import draw_icon
from voiceassist.ui.orb import Mood

_SIZE = 48
_SYMBOL = QRectF(10, 10, 28, 28)
_CLICKS = (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick)


class TrayIcon(QSystemTrayIcon):
    opened = Signal()
    toggled_listening = Signal()
    turned_off = Signal()
    quit_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._menu = QMenu()
        self.setContextMenu(self._menu)
        self.activated.connect(self._on_click)
        self.set_mood(Mood.OFF)

    def set_mood(self, mood: Mood) -> None:
        self.setIcon(_badge(mood))
        self.setToolTip(f"Voice Assistant: {mood.value.label}")
        self._menu.clear()
        fill_menu(self._menu, self, mood)

    def _on_click(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in _CLICKS:
            self.opened.emit()


def fill_menu(menu: QMenu, source: QWidget | TrayIcon, mood: Mood) -> None:
    """What the icon and the small circle offer. Both have these signals."""
    menu.addAction("Show window", source.opened.emit)
    menu.addAction(
        "Stop listening" if mood.is_listening else "Start listening",
        source.toggled_listening.emit,
    )
    if mood.is_on:
        menu.addAction("Turn off completely", source.turned_off.emit)
    menu.addSeparator()
    menu.addAction("Quit", source.quit_requested.emit)


def _badge(mood: Mood) -> QIcon:
    """A disc in the color of the mood, with its symbol."""
    pixmap = QPixmap(QSize(_SIZE, _SIZE))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(mood.value.color))
    painter.drawEllipse(QRectF(1, 1, _SIZE - 2, _SIZE - 2))
    draw_icon(painter, mood.value.symbol, _SYMBOL, "#ffffff")
    painter.end()
    return QIcon(pixmap)
