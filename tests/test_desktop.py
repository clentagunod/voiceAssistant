"""Moves real windows and presses real keys. Runs only on a virtual screen that is still empty, so
it never takes over yours:

VOICEASSIST_SCREEN_TEST=1 xvfb-run -a pytest tests/test_desktop.py
"""

import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

from voiceassist.actions.desktop import Desktop
from voiceassist.actions.errors import ActionError
from voiceassist.actions.reader import TextFinder
from voiceassist.system import wait_for

pytestmark = [
    pytest.mark.screen,
    pytest.mark.skipif(
        os.environ.get("VOICEASSIST_SCREEN_TEST") != "1" or not shutil.which("xfwm4"),
        reason="needs xfwm4 and a virtual screen",
    ),
]

# A window with a text box. It saves the text, how far the mouse wheel was turned, and each click.
_APP = """
import sys
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QPlainTextEdit
app = QApplication([sys.argv[1]])
app.setDesktopFileName(sys.argv[1])
class Box(QPlainTextEdit):
    def wheelEvent(self, event):
        wheel.write_text(wheel.read_text() + ("d" if event.angleDelta().y() < 0 else "u"))
    def mousePressEvent(self, event):
        self.click(str(event.button().value))
    def mouseDoubleClickEvent(self, event):
        self.click("double")
    def click(self, how):
        clicks.write_text(clicks.read_text() + how + " ")
    def keep(self):
        text.write_text(self.toPlainText(), encoding="utf-8")
folder = Path(sys.argv[2])
text, wheel, clicks = folder / "text", folder / "wheel", folder / "clicks"
text.touch(), wheel.touch(), clicks.touch()
box = Box()
box.textChanged.connect(box.keep)
box.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
box.setWindowTitle(sys.argv[1])
box.resize(500, 400)
box.show()
if "dialog" in sys.argv:
    question = QMessageBox(QMessageBox.Icon.Question, "Really?", "Really?", parent=box)
    question.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
    question.open()
app.exec()
"""


@pytest.fixture(scope="module")
def manager():
    """A window manager of its own. A screen that has one already is somebody's real one."""
    desktop = Desktop()
    desktop._connect()
    if desktop._numbers(desktop._root, "_NET_SUPPORTING_WM_CHECK"):
        pytest.skip("this is a real screen")
    process = subprocess.Popen(
        ["dbus-run-session", "--", "xfwm4", "--compositor=off"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert wait_for(lambda: desktop._numbers(desktop._root, "_NET_SUPPORTING_WM_CHECK"), 10)
    yield
    os.killpg(process.pid, signal.SIGTERM)
    process.wait(5)


@pytest.fixture
def start(manager, tmp_path):
    """Opens a window with a text box. Returns the folder where it writes what happened."""
    started = []

    def start(name, dialog=False):
        folder = tmp_path / name
        folder.mkdir()
        before = len(Desktop().windows())
        started.append(
            subprocess.Popen(
                [sys.executable, "-c", _APP, name, str(folder), *(["dialog"] * dialog)],
                env={**os.environ, "QT_QPA_PLATFORM": "xcb"},
            )
        )
        assert wait_for(lambda: len(Desktop().windows()) > before, 15)
        return folder

    yield start
    for process in started:
        process.terminate()
        process.wait(5)


@pytest.fixture
def desktop():
    return Desktop()


def reads(path, text):
    return wait_for(lambda: path.read_text(encoding="utf-8") == text, 3)


def test_an_empty_screen_is_explained(manager, desktop):
    with pytest.raises(ActionError, match="No window is open"):
        desktop.current()


def test_text_arrives_letter_by_letter(start, desktop):
    folder = start("notes")
    text = "Ana_99@School.ph costs $5 & 3%!\nñ é € “quoted”"
    desktop.write(text)
    assert reads(folder / "text", text)
    desktop.press("ctrl+a delete")
    assert reads(folder / "text", "")
    desktop.press("Caps_Lock")
    try:
        desktop.write("aB3$ñ")
        assert reads(folder / "text", "aB3$ñ")  # a password must arrive as it was meant
        assert desktop._keyboard()[1]  # and the user finds the keyboard as it was
    finally:
        desktop.press("Caps_Lock")


def test_windows_are_found_arranged_and_closed(start, desktop):
    start("first")
    folder = start("second")
    assert [w.title for w in desktop.windows()] == ["second", "first"]
    first = desktop.windows()[1]
    desktop.focus(first)
    assert desktop.current().id == first.id
    width, height = desktop.screen()

    def box():
        return next(w.box for w in desktop.windows() if w.id == first.id)

    desktop.maximize(first)
    assert wait_for(lambda: box()[2] == width, 3)
    desktop.tile(first, "right")
    assert wait_for(lambda: box()[0] >= width // 2 and width * 0.45 < box()[2] <= width // 2, 3)
    desktop.fill_screen(first)
    assert wait_for(lambda: box()[2:] == (width, height), 3)
    desktop.restore(first)
    desktop.minimize(first)
    assert wait_for(lambda: desktop.current().title == "second", 3)
    desktop.write("ok")
    assert reads(folder / "text", "ok")
    desktop.focus(first)  # also from the taskbar
    desktop.close(first)
    assert wait_for(lambda: [w.title for w in desktop.windows()] == ["second"], 3)


def test_an_open_dialog_gets_the_keys(start, desktop):
    folder = start("notes", dialog=True)
    assert wait_for(lambda: desktop.current().title == "Really?", 3)
    desktop.press("escape")
    assert wait_for(lambda: desktop.current().title == "notes", 3)
    desktop.write("ok")
    assert reads(folder / "text", "ok")


def test_a_window_can_move_to_another_workspace(start, desktop):
    start("notes")
    assert desktop.workspaces() > 1 and desktop.workspace() == 0
    desktop.go_to_workspace(1, desktop.current())
    assert wait_for(lambda: desktop.workspace() == 1 and desktop.windows()[0].workspace == 1, 3)
    desktop.go_to_workspace(0)
    assert wait_for(lambda: desktop.workspace() == 0, 3)
    with pytest.raises(ActionError):
        desktop.current()


def test_the_wheel_turns_over_the_window_and_the_mouse_returns(start, desktop):
    folder = start("notes")
    desktop.move(3, 5)
    desktop.scroll(2)
    desktop.scroll(-1)
    assert reads(folder / "wheel", "ddu")
    assert desktop.pointer() == (3, 5)


def test_the_mouse_clicks_where_it_should(start, desktop):
    folder = start("notes")
    x, y, width, height = desktop.current().box
    desktop.move(x + width // 2, y + height // 2)
    assert desktop.pointer() == (x + width // 2, y + height // 2)
    desktop.click()
    desktop.click(3)
    assert reads(folder / "clicks", "1 2 ")  # Qt calls the right button 2.
    desktop.click(times=2)
    assert reads(folder / "clicks", "1 2 1 double ")
    desktop.move(-50, 99999)  # not outside the screen
    assert desktop.pointer() == (0, desktop.screen()[1] - 1)


def test_a_long_text_is_taken_back_quickly(start, desktop):
    folder = start("notes")
    text = "All plants need light, water and air. " * 10
    desktop.write(text)
    assert reads(folder / "text", text)
    begun = time.monotonic()
    desktop.press(" ".join(["backspace"] * len(text)))
    assert reads(folder / "text", "")
    assert time.monotonic() - begun < 4


def test_the_assistants_own_window_is_never_used(start, desktop, qapp):
    from PySide6.QtWidgets import QWidget

    start("notes")
    own = QWidget()
    own.setWindowTitle("The assistant")
    own.show()
    qapp.processEvents()
    assert wait_for(lambda: qapp.processEvents() or desktop._active() == own.winId(), 5)
    assert desktop.current().title == "notes"
    desktop.press("ctrl+a")
    assert wait_for(lambda: qapp.processEvents() or desktop._active() != own.winId(), 3)


def test_only_what_is_selected_in_this_window_is_read(start, desktop):
    folder = start("notes")
    finder = TextFinder(desktop, office_text=str, may_look=lambda: False)
    assert finder.selected() == ""
    desktop.write("Plants need light – and water.")
    assert reads(folder / "text", "Plants need light – and water.")
    desktop.press("ctrl+a")
    assert wait_for(finder.selected, 3) == "Plants need light – and water."
    start("other")
    assert finder.selected() == ""  # It was selected in another window.


def test_app_management_uses_only_the_requested_windows(start, desktop):
    from voiceassist.actions.windows import Windows

    start("notepad")
    start("sketchpad")
    apps = Windows(desktop)
    assert "Sketchpad" in apps.do("current")
    assert "Notepad" in apps.status("notepad")
    apps.with_named("close", "notepad")
    assert [w.title for w in desktop.windows()] == ["sketchpad"]
    apps.do("close")
    assert desktop.windows() == []
