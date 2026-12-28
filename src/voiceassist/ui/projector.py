"""Large windows for the whole class. They stay above a slideshow, and a click closes them."""

import time
from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QScreen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from voiceassist.actions.display import Caption, Countdown, clock_face
from voiceassist.ui import theme
from voiceassist.ui.widgets import cover_everything, label, restyle

_STAY_ON_TOP_MS = 1000
_MARGIN = 24  # between a small window and the edge of the screen
_COUNT_MS = 100
_ZERO_STAYS_MS = 10_000
_DIGITS_SHARE = 0.8, 0.5  # of the width and the height of the screen
_SMALL_DIGITS_SHARE = 0.3, 0.14
_TEXT_SHARE = 0.18  # of the height of the digits, for the words around them
_SMALLEST_TEXT = 18  # pixels
_MEASURED_AT = 100
_METER_MS = 100
_METER_SHARE = 0.07, 0.6  # of the width and the height of the screen
_METER_TOP = 0.12  # of the height, so that captions have room below it
_NARROWEST_METER = 84  # pixels, for "100%"
_CALM = 0.07  # how much of a new value counts, so that one cough doesn't turn it red
_CALM_AGAIN = 0.05  # below the limit
_BARS = 20
_CAPTION_SHARE = 0.9, 0.045  # the width, and the height of the letters
_CAPTION_LINES = 2
_REMEMBERED_LINES = 6
_CAPTION_STAYS_MS = 8000

ScreenChoice = Callable[[], QScreen]


def class_screen(wants_second: bool) -> QScreen:
    """Where the class looks: the second screen if there is one, or else the main one."""
    main = QGuiApplication.primaryScreen()
    others = [screen for screen in QGuiApplication.screens() if screen is not main]
    return others[0] if wants_second and others else main


class ClassWindow(QWidget):
    """What all of them have in common. `place` says on which screen it belongs."""

    def __init__(self, place: ScreenChoice, *flags: Qt.WindowType) -> None:
        super().__init__()
        self._place = place
        cover_everything(self, *flags)
        self.setObjectName("board")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setToolTip("Click to close")
        self._over = QTimer(self)
        self._over.setSingleShot(True)
        self._over.timeout.connect(self.hide)
        self._raiser = QTimer(self)
        self._raiser.setInterval(_STAY_ON_TOP_MS)
        self._raiser.timeout.connect(self.raise_)

    @property
    def area(self) -> QRect:
        """The part of the screen that can be used."""
        return self._place().availableGeometry()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self._raiser.start()  # A slideshow that starts later would cover it.

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self._raiser.stop()

    def mousePressEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        self.hide()


class CountdownWindow(ClassWindow):
    """The time that is left: large in the middle, or small in a corner."""

    def __init__(self, place: ScreenChoice) -> None:
        super().__init__(place)
        self._countdown = Countdown()
        self.name = label(name="boardTitle", wrap=False)
        self.digits = label(name="boardText", wrap=False)
        self.then = label(name="boardTitle", wrap=False)
        self._lines = QVBoxLayout(self)
        for line in (self.name, self.digits, self.then):
            line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._lines.addWidget(line)
        self._counter = QTimer(self)
        self._counter.setInterval(_COUNT_MS)
        self._counter.timeout.connect(self._count)

    def show_countdown(self, countdown: Countdown) -> None:
        self._over.stop()
        self._countdown = countdown
        if countdown.ends is None:
            self.hide()
            return
        self.name.setText(countdown.name[:1].upper() + countdown.name[1:])
        self.then.setText(f"Then: {countdown.then}")
        self.name.setVisible(bool(countdown.name))
        self.then.setVisible(bool(countdown.then) and not countdown.is_small)
        restyle(self, "board")
        self._counter.start()
        self._count()
        self._arrange()
        self.show()
        self.raise_()

    def _count(self) -> None:
        left = self._countdown.ends - time.monotonic()
        self.digits.setText(clock_face(left))
        is_short = 0 < left <= self._countdown.warn_before
        restyle(self.digits, "boardAlmostOver" if is_short else "boardText")
        if left <= 0:
            self._counter.stop()
            restyle(self, "boardOver")
            self._over.start(_ZERO_STAYS_MS)

    def _arrange(self) -> None:
        """As large as it fits. The size stays the same while the digits change."""
        area, is_small = self.area, self._countdown.is_small
        wide, high = _SMALL_DIGITS_SHARE if is_small else _DIGITS_SHARE
        widest = "".join("8" if digit.isdigit() else digit for digit in self.digits.text())
        font = QFont(self.font())
        font.setPixelSize(_MEASURED_AT)
        font.setWeight(QFont.Weight.DemiBold)
        measured = QFontMetrics(font)
        fits = min(
            area.width() * wide / measured.horizontalAdvance(widest),
            area.height() * high / measured.height(),
        )
        digits = round(_MEASURED_AT * fits)
        words = max(_SMALLEST_TEXT, round(digits * _TEXT_SHARE))
        self._lines.setContentsMargins(words, words // 2, words, words // 2)
        self._lines.setSpacing(0)
        self.digits.setStyleSheet(f"font-size: {digits}px;")
        self.digits.setMinimumWidth(round(measured.horizontalAdvance(widest) * fits))
        for line in (self.name, self.then):
            line.setStyleSheet(f"font-size: {words}px;")
        self.setMaximumWidth(area.width())
        self.adjustSize()
        place = self.rect()
        if is_small:
            place.moveTopRight(area.topRight() + QPoint(-_MARGIN, _MARGIN))
        else:
            place.moveCenter(area.center())
        self.move(place.topLeft())

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self._counter.stop()


class NoiseWindow(ClassWindow):
    """How loud it is, as a bar at the left edge. It turns red when it is too loud."""

    def __init__(
        self,
        place: ScreenChoice,
        level: Callable[[], float | None],
        limit: Callable[[], int],
    ) -> None:
        """`level` is the loudness from 0 to 1, or None while the assistant itself speaks. `limit`
        is the percentage from where it is too loud."""
        super().__init__(place)
        self._measure = level
        self._limit = limit
        self.level = 0.0  # over the last seconds
        self.is_too_loud = False
        self._meter = QTimer(self)
        self._meter.setInterval(_METER_MS)
        self._meter.timeout.connect(self.listen)

    def show_meter(self, is_shown: bool) -> None:
        if not is_shown:
            self.hide()
            return
        area = self.area
        wide, high = _METER_SHARE
        size = max(_NARROWEST_METER, round(area.width() * wide)), round(area.height() * high)
        self.setFixedSize(*size)
        self.move(area.left() + _MARGIN, area.top() + round(area.height() * _METER_TOP))
        self.level, self.is_too_loud = 0.0, False
        restyle(self, "board")
        self._meter.start()
        self.show()
        self.raise_()

    def listen(self) -> None:
        now = self._measure()
        if now is None:
            return
        self.level += _CALM * (now - self.level)
        limit = self._limit() / 100
        too_loud = self.level >= (limit - _CALM_AGAIN if self.is_too_loud else limit)
        if too_loud is not self.is_too_loud:
            self.is_too_loud = too_loud
            restyle(self, "boardOver" if too_loud else "board")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().paintEvent(event)
        painter = QPainter(self)
        font = QFont(self.font())
        font.setPixelSize(max(_SMALLEST_TEXT, self.width() // 4))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("white"))
        inside = self.rect().adjusted(14, 14, -14, -10)
        words = QRect(inside)
        words.setTop(inside.bottom() - QFontMetrics(font).height())
        painter.drawText(words, Qt.AlignmentFlag.AlignCenter, f"{round(self.level * 100)}%")
        inside.setBottom(words.top() - 6)
        limit, step = self._limit() / 100, inside.height() / _BARS
        for i in range(_BARS):
            share = (i + 0.5) / _BARS
            bar = QRect(
                inside.left(),
                round(inside.bottom() - (i + 1) * step) + 3,
                inside.width(),
                round(step) - 4,
            )
            if self.is_too_loud:
                lit = QColor("white")
            else:
                lit = QColor(theme.ALMOST_OVER if share >= limit else theme.STATE_HEARING)
            painter.fillRect(bar, lit if share <= self.level else QColor(255, 255, 255, 40))
        y = round(inside.bottom() - limit * inside.height())
        painter.fillRect(QRect(6, y, self.width() - 12, 3), QColor("white"))

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self._meter.stop()


class CaptionWindow(ClassWindow):
    """What the teacher says, as two lines at the bottom. The mouse goes right through them."""

    def __init__(self, place: ScreenChoice) -> None:
        super().__init__(place, Qt.WindowType.WindowTransparentForInput)
        self.text = label(name="boardText", wrap=False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(_MARGIN, _MARGIN // 2, _MARGIN, _MARGIN // 2)
        layout.addWidget(self.text)
        self._said: list[str] = []  # the words of finished sentences
        self._saying: list[str] = []
        self._over.timeout.connect(self._forget)

    def show_caption(self, caption: Caption) -> None:
        self._saying = caption.text.split()
        if caption.is_finished:
            self._said, self._saying = self._said + self._saying, []
        if caption.is_over or not (self._said or self._saying):
            self.hide()
            self._forget()
            return
        self._arrange()
        self.show()
        self.raise_()
        self._over.start(_CAPTION_STAYS_MS)

    def _forget(self) -> None:
        self._said, self._saying = [], []

    def _arrange(self) -> None:
        area = self.area
        wide, high = _CAPTION_SHARE
        size = max(_SMALLEST_TEXT, round(area.height() * high))
        self.text.setStyleSheet(f"font-size: {size}px;")
        self.text.ensurePolished()
        width = round(area.width() * wide) - 2 * _MARGIN
        fits = self.text.fontMetrics().horizontalAdvance
        # Broken from the beginning, so that words don't jump to another line while more come.
        lines: list[list[str]] = [[]]
        for word in self._said + self._saying:
            if lines[-1] and fits(" ".join([*lines[-1], word])) > width:
                lines.append([])
            lines[-1].append(word)
        if (extra := len(lines) - _REMEMBERED_LINES) > 0:
            self._said = self._said[sum(map(len, lines[:extra])) :]
        shown = lines[-_CAPTION_LINES:]
        self.text.setText("\n".join(map(" ".join, shown)))
        line_height = self.text.fontMetrics().lineSpacing()
        self.setFixedSize(width + 2 * _MARGIN, _CAPTION_LINES * line_height + 2 * _MARGIN)
        place = self.rect()
        place.moveCenter(area.center())
        place.moveBottom(area.bottom() - _MARGIN)
        self.move(place.topLeft())
