"""Line icons, drawn from small SVG outlines so they stay sharp at any size."""

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_OUTLINES = {
    "home": "M4 11l8-7 8 7M6 9.5V20h12V9.5M10 20v-6h4v6",
    "commands": "M4 5h16v11H11l-5 4v-4H4zM8 9h8M8 12h5",
    "actions": "M13 3L5 14h6l-1 7 8-11h-6z",
    "files": "M6 3h8l4 4v14H6zM14 3v4h4M10.5 12.5L12 11v6",
    "apps": "M4 4h6.5v6.5H4zM13.5 4H20v6.5h-6.5zM4 13.5h6.5V20H4zM13.5 13.5H20V20h-6.5z",
    "organizer": "M10 6.5h10M10 12h10M10 17.5h10M4 6.5l1.3 1.3L8 5M4 12l1.3 1.3L8 10.5"
    "M4 17.5l1.3 1.3L8 16",
    "models": "M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9",
    "settings": "M4 7h9M17 7h3M4 17h3M11 17h9M13 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0"
    "M7 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
    "history": "M4 12a8 8 0 1 0 2.5-5.8M4 4v4h4M12 8v4.5l3 2",
    "shrink": "M20 4l-6 6M14 5v5h5M4 20l6-6M10 19v-5H5",
    "microphone": "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z"
    "M6 11a6 6 0 0 0 12 0M12 17v4M9 21h6",
    "speaking": "M5 10v4M8.5 7v10M12 4v16M15.5 7v10M19 10v4",
    "asleep": "M19 14.5A7.5 7.5 0 0 1 9.5 5 7.5 7.5 0 1 0 19 14.5z",
    "working": "M6 12h.01M12 12h.01M18 12h.01",
    "problem": "M12 5v8M12 18h.01",
}
_HEAVY = {"working": 3.4, "problem": 2.8}


def draw_icon(painter: QPainter, name: str, area: QRectF, color: str) -> None:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{_HEAVY.get(name, 1.8)}" stroke-linecap="round" '
        f'stroke-linejoin="round"><path d="{_OUTLINES[name]}"/></svg>'
    )
    QSvgRenderer(QByteArray(svg.encode())).render(painter, area)


def icon(name: str, color: str, active_color: str = "") -> QIcon:
    """An icon that can change colour when its item is selected."""
    result = QIcon()
    result.addPixmap(_pixmap(name, color), QIcon.Mode.Normal)
    result.addPixmap(_pixmap(name, active_color or color), QIcon.Mode.Selected)
    return result


def _pixmap(name: str, color: str) -> QPixmap:
    pixmap = QPixmap(QSize(48, 48))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_icon(painter, name, QRectF(0, 0, 48, 48), color)
    painter.end()
    return pixmap
