"""Running quietly next to the clock, starting with the computer, and never twice."""

import shlex
import sys

import pytest
from PySide6.QtWidgets import QSystemTrayIcon

from voiceassist import autostart
from voiceassist.core.assistant import State
from voiceassist.ui.app import MainWindow
from voiceassist.ui.only_one import OnlyOne


@pytest.fixture
def config(data):
    """Where the desktop looks for programs that start with the computer."""
    return data / "config" / "autostart" / "voiceassist.desktop"


@pytest.fixture
def window(qtbot, database, config, monkeypatch):
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", lambda *_: True)
    window = MainWindow(database)
    qtbot.addWidget(window)
    window.show()
    yield window
    window.quit()


def texts(menu):
    return [action.text() for action in menu.actions() if action.text()]


def test_starting_with_the_computer_can_be_switched(config):
    assert not autostart.is_on()
    autostart.switch(False)
    assert not config.exists()
    autostart.switch(True)
    assert autostart.is_on()
    lines = dict(line.split("=", 1) for line in config.read_text().splitlines()[1:])
    assert shlex.split(lines["Exec"])[1:] == ["-m", "voiceassist", "gui", "--background"]
    autostart.switch(False)
    assert not config.exists()


def test_switched_off_in_the_desktops_own_settings(config):
    autostart.switch(True)
    config.write_text(config.read_text() + "Hidden=true\n")
    assert not autostart.is_on()
    autostart.switch(True)
    assert autostart.is_on()


def test_odd_folder_names_are_written_safely(config, monkeypatch):
    monkeypatch.setattr(sys, "executable", '/home/a b/$x/50%/"py"')
    autostart.switch(True)
    line = next(li for li in config.read_text().splitlines() if li.startswith("Exec="))
    assert line.startswith('Exec="/home/a b/\\\\$x/50%%/\\\\"py\\\\"" -m')


def test_the_setting_takes_effect_in_both_places(window, config, run):
    window.settings.fields["window.autostart"].setChecked(True)
    window.settings.save()
    assert window.settings.message.text() == "Settings saved."
    assert config.exists()
    assert run("config", "set", "window.autostart", "off")[0] == 0
    assert not config.exists()


def test_closing_quits_unless_it_should_stay(window, qtbot, database):
    database.set("window.stay", True)
    window.close()
    assert not window.isVisible() and window.tray.isVisible()
    window.tray.opened.emit()
    assert window.isVisible()
    with qtbot.waitSignal(window.closed):
        window.tray.quit_requested.emit()
    assert not window.tray.isVisible()


def test_closing_quits_without_a_place_to_stay(window, qtbot, database, monkeypatch):
    database.set("window.stay", True)
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", lambda *_: False)
    with qtbot.waitSignal(window.closed):
        window.close()


def test_the_icon_shows_what_it_is_doing(window):
    menu = window.tray.contextMenu()
    assert texts(menu) == ["Show window", "Start listening", "Quit"]
    assert window.tray.toolTip() == "Voice Assistant: Not listening"
    window.engine.event.emit(State.ASLEEP)
    assert texts(menu) == ["Show window", "Start listening", "Turn off completely", "Quit"]
    assert window.tray.toolTip() == "Voice Assistant: Asleep"
    window.engine.event.emit(State.WAITING)
    assert texts(menu)[1] == "Stop listening"


def test_a_second_start_shows_the_first_window(qtbot, tmp_path):
    first, second = OnlyOne(str(tmp_path)), OnlyOne(str(tmp_path))
    assert first.is_first(b"show")
    with qtbot.waitSignal(first.called):
        assert not second.is_first(b"show")
    with qtbot.assertNotEmitted(first.called, wait=100):
        assert not second.is_first(b"")  # started with the computer
    first.close()
    assert second.is_first(b"show")
    second.close()
