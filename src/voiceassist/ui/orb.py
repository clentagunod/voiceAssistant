"""The animated listening circle. Each state has its own colour, symbol and movement."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from voiceassist.ui import theme
from voiceassist.ui.icons import draw_icon


@dataclass(frozen=True)
class _Look:
    label: str
    color: str
    symbol: str
    moves: bool


class Mood(Enum):
    OFF = _Look("Not listening", theme.STATE_OFF, "microphone", False)
    ASLEEP = _Look("Asleep", theme.STATE_ASLEEP, "asleep", False)
    LISTENING = _Look("Listening", theme.STATE_LISTENING, "microphone", True)
    HEARING = _Look("Hearing you", theme.STATE_HEARING, "microphone", True)
    WORKING = _Look("Working", theme.STATE_WORKING, "working", True)
    SPEAKING = _Look("Speaking", theme.STATE_SPEAKING, "speaking", True)
    PROBLEM = _Look("Problem", theme.STATE_PROBLEM, "problem", False)

    @property
    def is_on(self) -> bool:
        """The microphone is in use."""
        return self not in (Mood.OFF, Mood.PROBLEM)

    @property
    def is_listening(self) -> bool:
        return self.is_on and self is not Mood.ASLEEP


# Sizes are parts of the widget's width, so the same drawing works large and small.
_DISC = 0.29
_EDGE = 0.48
_FRAME_MS = 33
_PULSE_SECONDS = 3.2
_SPIN_SECONDS = 1.1
_RIPPLE_SECONDS = 1.8
_RIPPLES = 3


class Orb(QAbstractButton):
    def __init__(self, level: Callable[[], float], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._read_level = level
        self._level = 0.0
        self._keyboard_focus = False
        self._mood = Mood.OFF
        self._color = QColor(Mood.OFF.value.color)
        self._time = QElapsedTimer()
        self._time.start()
        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_MS)
        self._timer.timeout.connect(self._advance)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(self._mood.value.label)

    @property
    def mood(self) -> Mood:
        return self._mood

    @property
    def is_animating(self) -> bool:
        return self._timer.isActive()

    def set_mood(self, mood: Mood) -> None:
        if mood is self._mood:
            return
        self._mood = mood
        self.setAccessibleName(mood.value.label)
        self._time.restart()
        if self.isVisible():
            self._timer.start()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(280, 280)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return QSize(150, 150)

    def hitButton(self, position) -> bool:  # noqa: N802 - Qt's name
        """Only the circle itself is clickable, not the corners around it."""
        offset = QPointF(position) - QRectF(self.rect()).center()
        return math.hypot(offset.x(), offset.y()) <= self._size() * _EDGE

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._keyboard_focus = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
        )
        super().focusInEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self._timer.stop()  # Nothing to animate, so use no power.

    def _size(self) -> float:
        return min(self.width(), self.height(), 320)

    def _advance(self) -> None:
        target = self._read_level() if self._mood is Mood.HEARING else 0.0
        # Rise quickly with the voice and fall gently, like a sound meter.
        self._level += (target - self._level) * (0.5 if target > self._level else 0.15)
        goal = QColor(self._mood.value.color)
        self._color = _blend(self._color, goal, 0.25)
        if self._color == goal and not self._mood.value.moves:
            self._timer.stop()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw(painter, QRectF(self.rect()).center(), self._size())

    def draw(self, painter: QPainter, center: QPointF, size: float) -> None:
        seconds = self._time.elapsed() / 1000

        def circle(radius: float, strength: float) -> None:
            color = QColor(self._color)
            color.setAlphaF(max(0.0, min(1.0, strength)))
            painter.setBrush(color)
            painter.drawEllipse(center, radius * size, radius * size)

        painter.setPen(Qt.PenStyle.NoPen)
        if self._mood is Mood.SPEAKING:
            for index in range(_RIPPLES):
                progress = (seconds / _RIPPLE_SECONDS + index / _RIPPLES) % 1
                circle(_DISC + (_EDGE - _DISC) * progress, 0.32 * (1 - progress))
        else:
            if self._mood is Mood.HEARING:
                swell = self._level
            elif self._mood is Mood.LISTENING:
                swell = (1 - math.cos(math.tau * seconds / _PULSE_SECONDS)) / 2
            else:
                swell = 0.25
            circle(_DISC + 0.05 + 0.14 * swell, 0.13)
            circle(_DISC + 0.03 + 0.07 * swell, 0.22)

        circle(_DISC, 1)
        if self.underMouse() and self.isEnabled():
            painter.setBrush(QColor(255, 255, 255, 28))
            painter.drawEllipse(center, _DISC * size, _DISC * size)
        if self._mood is Mood.WORKING:
            self._ring(painter, center, size, _DISC + 0.055, seconds / _SPIN_SECONDS)

        half = 0.13 * size
        area = QRectF(center.x() - half, center.y() - half, 2 * half, 2 * half)
        draw_icon(painter, self._mood.value.symbol, area, "#ffffff")
        if self.hasFocus() and self._keyboard_focus:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.INK), 2))
            painter.drawEllipse(center, _EDGE * size, _EDGE * size)

    def _ring(
        self, painter: QPainter, center: QPointF, size: float, radius: float, turns: float
    ) -> None:
        pen = QPen(self._color, max(2.0, 0.018 * size))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        reach = radius * size
        area = QRectF(center.x() - reach, center.y() - reach, 2 * reach, 2 * reach)
        painter.drawArc(area, round(-360 * 16 * (turns % 1)), 100 * 16)
        painter.setPen(Qt.PenStyle.NoPen)


def _blend(start: QColor, goal: QColor, amount: float) -> QColor:
    def step(a: int, b: int) -> int:
        return b if abs(b - a) <= 3 else round(a + (b - a) * amount)

    return QColor(
        step(start.red(), goal.red()),
        step(start.green(), goal.green()),
        step(start.blue(), goal.blue()),
    )
