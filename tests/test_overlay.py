"""What is drawn over the other windows: the numbers to click, and what the class sees."""

import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from voiceassist.actions.display import Board, Caption, Countdown, Mark, Marks, NoiseMeter, as_text
from voiceassist.core.assistant import State
from voiceassist.ui import projector
from voiceassist.ui.app import MainWindow
from voiceassist.ui.overlay import BoardWindow, Numbers
from voiceassist.ui.projector import CaptionWindow, CountdownWindow, NoiseWindow, class_screen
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


@pytest.fixture
def countdown(qapp):
    apply_theme(qapp)
    window = CountdownWindow(QGuiApplication.primaryScreen)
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


def test_the_countdown_shows_what_is_left(countdown):
    countdown.show_countdown(Countdown(time.monotonic() + 299.5, "group work", "3 minutes sharing"))
    assert countdown.digits.text() == "5:00"
    assert (
        countdown.name.text() == "Group work" and countdown.then.text() == "Then: 3 minutes sharing"
    )
    area = QGuiApplication.primaryScreen().availableGeometry()
    assert area.contains(countdown.geometry())
    assert countdown.width() > 0.5 * area.width()
    for line in (countdown.name, countdown.digits, countdown.then):
        assert line.width() >= line.fontMetrics().horizontalAdvance(line.text())
    size = countdown.size()
    countdown._countdown = Countdown(time.monotonic() + 9.5)
    countdown._count()
    assert countdown.digits.text() == "0:10" and countdown.size() == size  # It must not jump.


def test_the_small_countdown_leaves_the_slide_visible(countdown):
    ends = time.monotonic() + 299.5
    countdown.show_countdown(Countdown(ends, "group work", "3 minutes sharing", is_small=True))
    area = QGuiApplication.primaryScreen().availableGeometry()
    assert area.contains(countdown.geometry())
    assert countdown.geometry().left() > area.center().x()
    assert countdown.geometry().bottom() < area.center().y()
    assert countdown.name.isVisible() and not countdown.then.isVisible()


def test_the_countdown_changes_its_colors_and_goes_away(countdown):
    countdown.show_countdown(Countdown(time.monotonic() + 61, warn_before=60))
    assert countdown.digits.objectName() == "boardText"
    countdown.show_countdown(Countdown(time.monotonic() + 59, warn_before=60))
    assert countdown.digits.objectName() == "boardAlmostOver"
    countdown.show_countdown(Countdown(time.monotonic(), warn_before=60))
    assert countdown.digits.text() == "0:00" and countdown.objectName() == "boardOver"
    assert countdown._over.isActive() and not countdown._counter.isActive()
    countdown.show_countdown(Countdown(time.monotonic() + 60))  # A new one began meanwhile.
    assert countdown.objectName() == "board" and not countdown._over.isActive()
    QTest.mouseClick(countdown, Qt.MouseButton.LeftButton)
    assert not countdown.isVisible() and not countdown._counter.isActive()
    countdown.show_countdown(Countdown(time.monotonic() + 60))
    countdown.show_countdown(Countdown())
    assert not countdown.isVisible()


def test_the_noise_meter_turns_red_when_it_stays_loud(qapp):
    apply_theme(qapp)
    now = [0.9]
    noise = NoiseWindow(QGuiApplication.primaryScreen, lambda: now[0], lambda: 60)

    def pass_time(seconds):
        for _ in range(10 * seconds):
            noise.listen()

    noise.show_meter(True)
    assert QGuiApplication.primaryScreen().availableGeometry().contains(noise.geometry())
    noise.listen()
    assert not noise.is_too_loud  # One cough is no noise.
    pass_time(3)
    assert noise.is_too_loud and noise.objectName() == "boardOver"
    now[0] = 0.57
    pass_time(10)
    assert noise.is_too_loud  # Just below the limit, it must not flicker.
    now[0] = None  # The assistant speaks.
    pass_time(10)
    assert noise.level == pytest.approx(0.57, abs=0.01)
    now[0] = 0.3
    pass_time(10)
    assert not noise.is_too_loud and noise.objectName() == "board"
    noise.grab()  # Drawing must not fail.
    noise.show_meter(False)
    assert not noise.isVisible() and not noise._meter.isActive()
    noise.close()


@pytest.fixture
def captions(qapp):
    apply_theme(qapp)
    window = CaptionWindow(QGuiApplication.primaryScreen)
    yield window
    window.close()


def test_captions_show_the_last_two_lines(captions):
    captions.show_caption(Caption("Good morning, class."))
    captions.show_caption(Caption("Today we", is_finished=False))
    assert captions.text.text() == "Good morning, class. Today we"
    captions.show_caption(Caption("Today we talk", is_finished=False))
    captions.show_caption(Caption("Today we talk about plants."))
    assert (
        " ".join(captions.text.text().split()) == "Good morning, class. Today we talk about plants."
    )
    assert captions.windowFlags() & Qt.WindowType.WindowTransparentForInput
    area = QGuiApplication.primaryScreen().availableGeometry()
    size = captions.size()
    for i in range(100):
        captions.show_caption(Caption(f"This is sentence number {i} of a very long lesson."))
        assert captions.size() == size and area.contains(captions.geometry())
        lines = captions.text.text().splitlines()
        assert len(lines) <= 2 and lines[-1].endswith("lesson.")
        assert all(
            captions.text.fontMetrics().horizontalAdvance(line) <= size.width() for line in lines
        )
    assert len(captions._said) < 200  # It doesn't remember the whole lesson.


def test_captions_go_away(captions):
    captions.show_caption(Caption("Next", is_finished=False))
    captions.show_caption(Caption(""))  # It became a command.
    assert not captions.isVisible()
    captions.show_caption(Caption("Good morning."))
    assert captions.isVisible() and captions._over.isActive()
    captions._over.timeout.emit()  # after some silence
    assert not captions.isVisible()
    captions.show_caption(Caption("Hello."))
    assert captions.text.text() == "Hello."
    captions.show_caption(Caption(is_over=True))
    assert not captions.isVisible() and captions._said == []


def test_large_windows_are_on_the_second_screen(qapp, monkeypatch):
    main, beamer = object(), object()
    screens = [beamer, main]
    monkeypatch.setattr(
        projector,
        "QGuiApplication",
        SimpleNamespace(primaryScreen=lambda: main, screens=lambda: screens),
    )
    assert class_screen(wants_second=True) is beamer
    assert class_screen(wants_second=False) is main
    screens.remove(beamer)
    assert class_screen(wants_second=True) is main


def test_the_window_shows_them_until_the_assistant_stops(database, qapp):
    window = MainWindow(database)
    window.engine.event.emit(marks((10, 10, 50, 20)))
    window.engine.event.emit(Board("Score", (("A", "1"),)))
    window.engine.event.emit(Countdown(time.monotonic() + 60))
    window.engine.event.emit(NoiseMeter())
    window.engine.event.emit(Caption("Good morning."))
    shown = window.numbers, window.board, window.countdown, window.noise, window.captions
    assert all(each.isVisible() for each in shown)
    window.engine.event.emit(State.STOPPED)
    assert not any(each.isVisible() for each in shown)
    window.quit()


def test_in_a_terminal_they_are_text():
    assert as_text(Marks((Mark("1", (0, 0, 1, 1), "Home"), Mark("2", (0, 0, 1, 1))))) == "1 Home  2"
    assert as_text(Board("Score", (("Team A", "3"), ("Team B", "")))) == "Score\nTeam A  3\nTeam B"
