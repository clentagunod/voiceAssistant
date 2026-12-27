"""What is drawn over all other windows: numbers on what can be clicked, and the large board."""

from collections.abc import Iterator

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QRegion
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from voiceassist.actions.display import Board, Marks
from voiceassist.ui import theme
from voiceassist.ui.widgets import cover_everything, label

_FORGOTTEN_MS = 60_000  # Numbers that nobody uses must not stay in the way.
_NUMBER_SIZE, _GRID_NUMBER_SIZE = 13, 16  # pixels
_PADDING = 4
_STAY_ON_TOP_MS = 1000
_TEXT_SIZES = (120, 96, 72, 56, 44, 34, 28, 22, 18)  # The largest one that fits is used.
_TITLE_SIZE = 26
_BOARD_SHARE = 0.8  # of the screen
_BOARD_MARGIN = 48


class Numbers(QWidget):
    """Small labels all over the screen. The mouse goes right through them."""

    def __init__(self) -> None:
        super().__init__()
        cover_everything(self, Qt.WindowType.WindowTransparentForInput)
        self._labels: list[tuple[QRect, str]] = []
        self._font = QFont(self.font())
        self._forgotten = QTimer(self)
        self._forgotten.setSingleShot(True)
        self._forgotten.timeout.connect(self.hide)

    def show_marks(self, marks: Marks) -> None:
        if not marks.marks:
            self.hide()
            return
        self._font.setPixelSize(_GRID_NUMBER_SIZE if marks.is_grid else _NUMBER_SIZE)
        self._font.setBold(True)
        self.setGeometry(QGuiApplication.primaryScreen().virtualGeometry())
        # The desktop counts real pixels, and Qt fewer of them if everything is drawn larger.
        ratio = self.devicePixelRatioF()
        boxes = [QRect(*(round(value / ratio) for value in mark.box)) for mark in marks.marks]
        self._labels, taken = [], QRegion()
        for mark, box in zip(marks.marks, boxes, strict=True):
            place = self._place(mark.label, box.translated(-self.pos()), marks.is_grid, taken)
            self._labels.append((place, mark.label))
            taken += place
        if marks.is_grid:
            for box in boxes:
                area = box.translated(-self.pos())
                taken += QRect(area.topLeft(), QSize(area.width(), 1))
                taken += QRect(area.topLeft(), QSize(1, area.height()))
        # Cut out instead of see-through, so that it also works without desktop effects.
        self.setMask(taken)
        self._forgotten.start(_FORGOTTEN_MS)
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.STATE_HEARING))  # the lines of the grid
        painter.setFont(self._font)
        for place, text in self._labels:
            painter.fillRect(place, QColor(theme.CIRCLE_RIM))
            painter.fillRect(place.adjusted(1, 1, -1, -1), QColor(theme.NAVY))
            painter.setPen(QColor("white"))
            painter.drawText(place, Qt.AlignmentFlag.AlignCenter, text)

    def _place(self, text: str, box: QRect, is_grid: bool, taken: QRegion) -> QRect:
        """Where the label is easy to see, but hides neither the name nor another label."""
        metrics = QFontMetrics(self._font)
        size = QSize(metrics.horizontalAdvance(text) + 2 * _PADDING, metrics.height())
        if is_grid:
            place = QRect(QPoint(), size)
            place.moveCenter(box.center())
            return place
        places = [QRect(corner, size) for corner in _corners(box, size)]
        inside = [place for place in places if self.rect().contains(place)] or places[:1]
        return next((place for place in inside if not taken.intersects(place)), inside[0])


class BoardWindow(QWidget):
    """Large words for the whole class, such as the score. A click closes it."""

    def __init__(self) -> None:
        super().__init__()
        cover_everything(self)
        self.setObjectName("board")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setToolTip("Click to close")
        self._rows = QGridLayout(self)
        self._rows.setContentsMargins(*[_BOARD_MARGIN] * 4)
        self._rows.setHorizontalSpacing(_BOARD_MARGIN)
        self._over = QTimer(self)
        self._over.setSingleShot(True)
        self._over.timeout.connect(self.hide)
        self._raiser = QTimer(self)
        self._raiser.setInterval(_STAY_ON_TOP_MS)
        self._raiser.timeout.connect(self.raise_)

    def show_board(self, board: Board) -> None:
        self._over.stop()
        if not board.rows:
            self.hide()
            return
        area = QGuiApplication.primaryScreen().availableGeometry()
        most = area.size() * _BOARD_SHARE
        for size in _TEXT_SIZES:
            self._fill(board, size, most.width())
            wanted = self._rows.sizeHint()
            if wanted.width() <= most.width() and self._height(most.width()) <= most.height():
                break
        width = min(wanted.width(), most.width())
        self.setFixedSize(width, min(self._height(width), area.height()))
        place = QRect(QPoint(), self.size())
        place.moveCenter(area.center())
        self.move(place.topLeft())
        self.show()
        self.raise_()
        if board.seconds:
            self._over.start(board.seconds * 1000)

    def _height(self, width: int) -> int:
        return max(self._rows.heightForWidth(width), self._rows.sizeHint().height())

    def _fill(self, board: Board, size: int, widest: int) -> None:
        while self._rows.count():
            self._rows.takeAt(0).widget().deleteLater()
        if board.title:
            self._add(board.title, _TITLE_SIZE, 0, 0, 2, "boardTitle")
        for y, (left, right) in enumerate(board.rows, start=1):
            self._add(left, size, y, 0, 1 if right else 2)
            if right:
                # Long lists of names need lines, and short numbers must not be broken.
                text = self._add(right, size, y, 1, 1)
                longest = widest * 2 // 3
                is_long = text.fontMetrics().horizontalAdvance(right) > longest
                text.setWordWrap(is_long)
                text.setMinimumWidth(longest if is_long else 0)

    def _add(
        self, text: str, size: int, y: int, x: int, columns: int, name: str = "boardText"
    ) -> QLabel:
        result = label(text, name, wrap=False)
        result.setStyleSheet(f"font-size: {size}px;")
        self._rows.addWidget(result, y, x, 1, columns)
        result.show()  # Otherwise it has no size yet if the board is already open.
        result.ensurePolished()
        return result

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().showEvent(event)
        self._raiser.start()  # A slideshow that starts later would cover it.

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self._raiser.stop()

    def mousePressEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        self.hide()


def _corners(box: QRect, size: QSize) -> Iterator[QPoint]:
    """Half over a corner of the thing first, then its other corners, then around it."""
    width, height = size.width(), size.height()
    left, right = box.left() - width // 2, box.right() - width // 2
    top, bottom = box.top() - height // 2, box.bottom() - height // 2
    yield from (QPoint(left, top), QPoint(right, top), QPoint(left, bottom), QPoint(right, bottom))
    yield QPoint(box.center().x() - width // 2, box.bottom() + 1)
    yield QPoint(box.center().x() - width // 2, box.top() - height)
    yield QPoint(max(0, box.left()), max(0, box.top()))
