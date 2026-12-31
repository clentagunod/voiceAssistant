"""Colours and widget styling: cool neutrals, a navy sidebar and one teal accent."""

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

INK = "#172033"
MUTED = "#566377"
DISABLED = "#98a3b3"
PAGE = "#f5f7fa"
CARD = "#ffffff"
LINE = "#dbe1e9"
NAVY = "#14203a"
NAVY_HOVER = "#1f2e50"
NAVY_ACTIVE = "#293b63"
ON_NAVY = "#c9d3e4"
ACCENT = "#0b7a78"
ACCENT_HOVER = "#096462"
ACCENT_SOFT = "#dcefee"
DANGER = "#b83232"

# What the listening circle shows. Used in the window and in the small floating circle.
STATE_OFF = "#8a97aa"
STATE_ASLEEP = "#5d6b9c"
STATE_LISTENING = "#0e8583"
STATE_HEARING = "#10aaa2"
STATE_WORKING = "#d98a0b"
STATE_SPEAKING = "#2f6fde"
STATE_PROBLEM = "#c43c3c"
ALMOST_OVER = "#f5b942"  # Amber that is bright enough on navy.
CIRCLE_RIM = "#7d8dab"

STYLE = f"""
* {{ font-size: 14px; color: {INK}; }}
QMainWindow, QDialog, QMessageBox, #page, QScrollArea, #scrollBody {{ background: {PAGE}; }}
QScrollArea {{ border: none; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 6px 8px; }}

#sidebarFrame {{ background: {NAVY}; }}
#brand {{ color: white; font-size: 16px; font-weight: 600; padding: 22px 20px 18px 20px; }}
#sidebar {{ background: {NAVY}; border: none; outline: none; }}
#sidebar::item {{
    color: {ON_NAVY}; padding: 14px 16px; border-bottom: 1px solid {NAVY_HOVER};
    border-left: 3px solid transparent;
}}
#sidebar::item:hover {{ background: {NAVY_HOVER}; color: white; }}
#sidebar::item:selected {{
    background: {NAVY_ACTIVE}; color: white; border-left-color: {STATE_HEARING};
}}

#title {{ font-size: 22px; font-weight: 600; }}
#muted {{ color: {MUTED}; }}
#good {{ color: {ACCENT}; font-weight: 600; }}
#error {{ color: {DANGER}; }}
#section {{ font-size: 15px; font-weight: 600; padding-top: 10px; }}
#headline {{ font-size: 26px; font-weight: 600; }}
#detail {{ font-size: 16px; color: {MUTED}; }}

#card {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; }}
#cardTitle {{ font-weight: 600; }}
#notice {{ background: {ACCENT_SOFT}; border-top: 1px solid {LINE}; }}

#board {{ background: {NAVY}; border: 2px solid {CIRCLE_RIM}; }}
#boardTitle {{ color: {ON_NAVY}; }}
#boardText {{ color: white; font-weight: 600; }}
#boardAlmostOver {{ color: {ALMOST_OVER}; font-weight: 600; }}
#boardOver {{ background: {DANGER}; border: 2px solid white; }}
#boardOver QLabel {{ color: white; }}

QPushButton {{
    background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; padding: 8px 16px;
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {ACCENT_SOFT}; }}
QPushButton:focus {{ border: 2px solid {ACCENT}; padding: 7px 15px; }}
QPushButton:disabled {{ color: {DISABLED}; background: {PAGE}; border-color: {LINE}; }}
QPushButton#primary {{
    background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600;
}}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:focus {{ border: 2px solid {INK}; }}
QPushButton#primary:disabled {{ background: #a7c9c8; border-color: #a7c9c8; }}
QPushButton#danger {{ color: {DANGER}; }}
QPushButton#danger:disabled {{ color: {DISABLED}; }}

QLineEdit, QPlainTextEdit, QTextEdit {{
    background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; padding: 7px 9px;
    selection-background-color: {ACCENT}; selection-color: white;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled {{ background: {PAGE}; color: {DISABLED}; }}
/* Drawn by Fusion with the palette below: styled borders would remove their arrows. */
QComboBox, QAbstractSpinBox {{ min-height: 32px; }}
QComboBox QLineEdit, QAbstractSpinBox QLineEdit {{ border: none; padding: 0; }}

QTabWidget::pane {{ border: none; border-top: 1px solid {LINE}; }}
QTabBar::tab {{
    color: {MUTED}; background: transparent; padding: 9px 10px; font-weight: 600;
    border: none; border-bottom: 3px solid transparent;
}}
QTabBar::tab:hover {{ color: {INK}; }}
QTabBar::tab:selected {{ color: {ACCENT}; border-bottom-color: {ACCENT}; }}
QTabBar::tab:focus {{ background: {ACCENT_SOFT}; }}

QTableView, QListWidget#list {{
    background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; gridline-color: {LINE};
    selection-background-color: {ACCENT_SOFT}; selection-color: {INK}; outline: none;
}}
QListWidget#list::item {{ padding: 9px 12px; }}
QTableView::item {{ padding: 6px 2px; }}
QHeaderView::section {{
    background: {CARD}; color: {MUTED}; border: none; border-bottom: 1px solid {LINE};
    padding: 8px; font-weight: 600;
}}
QTableCornerButton::section {{
    background: {CARD}; border: none; border-bottom: 1px solid {LINE};
}}
QMenu {{ background: {CARD}; border: 1px solid {LINE}; padding: 6px 0; }}
QMenu::item {{ padding: 8px 24px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 6px 0; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: #bcc6d3; border-radius: 4px; min-height: 32px; margin: 2px;
}}
QScrollBar::handle:vertical:hover {{ background: {STATE_OFF}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QProgressBar {{
    background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; text-align: center;
}}
QProgressBar::chunk {{ background: #a5d3d1; border-radius: 5px; }}
"""


def apply_theme(app: QApplication) -> None:
    """Use the same light look everywhere, whatever the desktop theme is."""
    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: PAGE,
        QPalette.ColorRole.Base: CARD,
        QPalette.ColorRole.AlternateBase: PAGE,
        QPalette.ColorRole.Button: CARD,
        QPalette.ColorRole.WindowText: INK,
        QPalette.ColorRole.Text: INK,
        QPalette.ColorRole.ButtonText: INK,
        QPalette.ColorRole.PlaceholderText: MUTED,
        QPalette.ColorRole.ToolTipBase: CARD,
        QPalette.ColorRole.ToolTipText: INK,
        QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: CARD,
    }.items():
        palette.setColor(role, QColor(color))
    app.setStyle("Fusion")
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
