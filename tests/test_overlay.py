"""What is drawn over the other windows: the numbers to click, and the large board."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from voiceassist.actions.display import Board, Mark, Marks, as_text
from voiceassist.core.assistant import State
from voiceassist.ui.app import MainWindow
from voiceassist.ui.overlay import BoardWindow, Numbers
from voiceassist.ui.theme import apply_theme


@pytest.fixture
def numbers(qapp):
    window = Numbers()
    yield window
    window.close()


@pytest.fixture
def board(qapp):
    apply_theme(qapp)
    window = BoardWindow()
    yield window
    window.close()


def marks(*boxes, is_grid=False):
    things = (Mark(str(i), box) for i, box in enumerate(boxes, start=1))
    return Marks(tuple(things), is_grid)


def test_each_thing_gets_a_label_that_can_be_read(numbers):
    size = QGuiApplication.primaryScreen().virtualSize()
    icons = [(40 + 24 * i, 60, 22, 22) for i in range(12)]  # a row of small buttons
    edges = [(0, 0, 30, 20), (size.width() - 20, size.height() - 15, 20, 15)]
    numbers.show_marks(marks(*icons, *edges))
    places = [place for place, _ in numbers._labels]
    assert [text for _, text in numbers._labels] == [str(i) for i in range(1, 15)]
    assert all(numbers.rect().contains(place) for place in places)
    overlaps = [(a, b) for i, a in enumerate(places) for b in places[:i] if a.intersects(b)]
    assert overlaps == []
    assert all(numbers.mask().contains(place.center()) for place in places)
    assert not numbers.mask().contains(numbers.rect().center())  # The rest stays visible.


def test_the_grid_has_its_numbers_in_the_middle(numbers):
    numbers.show_marks(marks((0, 0, 200, 100), (200, 0, 200, 100), is_grid=True))
    centers = [place.center() for place, _ in numbers._labels]
    assert [(round(c.x(), -1), round(c.y(), -1)) for c in centers] == [(100, 50), (300, 50)]
    assert numbers.mask().contains(numbers.rect().topLeft())  # a line around each cell


def test_numbers_go_away(numbers):
    numbers.show_marks(marks((10, 10, 50, 20)))
    assert numbers.isVisible() and numbers._forgotten.isActive()
    numbers.show_marks(Marks())
    assert not numbers.isVisible()


@pytest.mark.parametrize(
    "board_shown",
    [
        Board(rows=(("Ana Reyes", ""),)),
        Board("Score", (("Team A", "3"), ("The Fighting Eagles of Section Seven", "12"))),
        Board("Groups", tuple((f"{i}", ", ".join(["Maria Clara Santos"] * 9)) for i in range(5))),
        Board("Groups", tuple((f"{i}", "Ana, Ben, Carl") for i in range(20))),
    ],
)
@pytest.mark.parametrize("is_open", [False, True])
def test_everything_on_the_board_is_visible(board, board_shown, is_open):
    if is_open:
        board.show_board(Board("Score", (("Team A", "3"),)))
        QTest.qWait(1)
    board.show_board(board_shown)
    area = QGuiApplication.primaryScreen().availableGeometry()
    assert area.contains(board.geometry())
    QTest.qWait(1)
    texts = [w for w in board.children() if hasattr(w, "text") and w.isVisible()]
    assert len(texts) == bool(board_shown.title) + sum(
        len([text for text in row if text]) for row in board_shown.rows
    )
    for text in texts:
        assert board.rect().contains(text.geometry())
        if not text.wordWrap():
            assert text.width() >= text.fontMetrics().horizontalAdvance(text.text())


def test_the_board_closes_by_a_click_or_in_time(board):
    name = Board(rows=(("Ana", ""),), seconds=8)
    board.show_board(name)
    assert board._over.remainingTime() > 7000
    QTest.mouseClick(board, Qt.MouseButton.LeftButton)
    assert not board.isVisible()
    board.show_board(Board("Score", (("A", "1"),)))
    assert not board._over.isActive()
    board.show_board(Board())
    assert not board.isVisible()


def test_the_window_shows_them_until_the_assistant_stops(database, qapp):
    window = MainWindow(database)
    window.engine.event.emit(marks((10, 10, 50, 20)))
    window.engine.event.emit(Board("Score", (("A", "1"),)))
    assert window.numbers.isVisible() and window.board.isVisible()
    window.engine.event.emit(State.STOPPED)
    assert not window.numbers.isVisible() and not window.board.isVisible()
    window.quit()


def test_in_a_terminal_they_are_text():
    assert as_text(Marks((Mark("1", (0, 0, 1, 1), "Home"), Mark("2", (0, 0, 1, 1))))) == "1 Home  2"
    assert as_text(Board("Score", (("Team A", "3"), ("Team B", "")))) == "Score\nTeam A  3\nTeam B"
