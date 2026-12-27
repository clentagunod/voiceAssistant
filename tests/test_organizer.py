"""The Organizer page, used the way a person would."""

from datetime import datetime

import pytest

from test_pages import ORGANIZER, answer, rows
from voiceassist.actions import logins
from voiceassist.actions.classroom import CLASSES, CURRENT_CLASS, ClassList
from voiceassist.actions.keyboard import TEXTS, SavedText
from voiceassist.actions.logins import LOGINS, Login
from voiceassist.actions.notes import NOTES, Note
from voiceassist.actions.reminders import REMINDERS, Reminder
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.core.assistant import Outcome
from voiceassist.core.dates import When, find_when, say_when
from voiceassist.storage.shelf import Shelf
from voiceassist.ui import organizer
from voiceassist.ui.app import MainWindow
from voiceassist.ui.organizer import EntryDialog


@pytest.fixture
def window(qtbot, database, menu):
    menu("calculator", Exec="gnome-calculator %U")
    window = MainWindow(database)
    qtbot.addWidget(window)
    window.show()
    window.sidebar.setCurrentRow(ORGANIZER)
    return window


@pytest.fixture
def show(window, monkeypatch):
    """Opens a tab by its name, and says yes to every question."""
    asked = []

    def show(name):
        tabs = window.organizer.tabs
        tabs.setCurrentIndex([tabs.tabText(i) for i in range(tabs.count())].index(name))
        return tabs.currentWidget()

    monkeypatch.setattr(organizer, "confirm", lambda _, question, __: not asked.append(question))
    show.asked = asked
    return show


def fill_in(monkeypatch, **texts):
    """Type these into the fields that begin like this, and save. Returns what was wrong."""
    problems = []

    def type_(dialog):
        for start, text in texts.items():
            name = next(name for name in dialog.fields if name.lower().startswith(start))
            field = dialog.fields[name]
            getattr(field, "setPlainText", getattr(field, "setText", None))(text)
        problems.append(dialog.check())

    answer(monkeypatch, EntryDialog, type_)
    return problems


def test_every_tab_explains_itself_while_it_is_empty(show):
    for name in ("Routines", "Reminders", "To-do list", "Classes", "Texts", "Logins"):
        tab = show(name)
        assert tab.empty.isVisible() and tab.empty.text() and not tab.table.isVisible()
        assert "Ana" in tab.explanation.text() or name == "Classes"
        assert tab.add.isEnabled() and not any(b.isEnabled() for b in tab.for_chosen)


def test_a_routine_is_checked_before_it_is_saved(show, database, monkeypatch):
    tab, shelf = show("Routines"), Shelf(database, ROUTINES, Routine)
    for texts, problem in (
        ({"when": "", "do": "next slide"}, "Give it a name that you can say."),
        ({"when": "do {text}", "do": "next slide"}, "Give it a name that you can say."),
        ({"when": "next slide", "do": "next slide"}, "“next slide” already does something else"),
        ({"when": "start class", "do": "\n \n"}, "Write at least one step."),
        ({"when": "start class", "do": "next slide\nopn file 1"}, "Did you mean “open file 1”?"),
    ):
        problems = fill_in(monkeypatch, **texts)
        tab.add.click()
        assert problem in problems[0] and shelf.all() == []
    fill_in(monkeypatch, when="Start  class", do="open file 1\n\nwait 5 seconds\nnext slide")
    tab.add.click()
    assert shelf.get(1) == Routine("Start class", ["open file 1", "wait 5 seconds", "next slide"])
    assert rows(tab.table) == [["Start class", "open file 1, wait 5 seconds, next slide"]]
    tab.table.selectRow(0)
    fill_in(monkeypatch, do="next slide")
    tab.edit.click()
    assert shelf.get(1) == Routine("Start class", ["next slide"])
    tab.for_chosen[0].click()
    assert tab.problem.text() == "Start listening on the Home page first."
    tab.table.selectRow(0)
    tab.remove.click()
    assert shelf.all() == [] and show.asked == ["Remove “Start class”?"]


def test_a_step_can_be_looked_up(show, qtbot):
    dialog = show("Routines").dialog(None)
    qtbot.addWidget(dialog)
    steps, search = (
        dialog.fields[name] for name in ("Do this\n(one step per line)", "Find a step")
    )
    found, insert = search.itemAt(0).widget(), search.itemAt(1).widget()
    assert found.count() > 900
    steps.setPlainText("open file 1\n")
    insert.click()  # Nothing was chosen yet.
    assert steps.toPlainText() == "open file 1\n"
    found.setEditText(next(t for i in range(found.count()) if "mute" in (t := found.itemText(i))))
    insert.click()
    assert steps.toPlainText() == "open file 1\nmute the sound" and found.currentText() == ""


def test_reminders_understand_the_time(show, database, monkeypatch):
    tab, shelf = show("Reminders"), Shelf(database, REMINDERS, Reminder)
    for texts, problem in (
        ({"remind": "", "when": "tomorrow at 3 PM"}, "What is it about?"),
        ({"remind": "call", "when": "soon"}, "I don't understand the time."),
        ({"remind": "call", "when": "tomorrow at 3 PM about the grades"}, "I don't understand"),
    ):
        problems = fill_in(monkeypatch, **texts)
        tab.add.click()
        assert problem in problems[0] and shelf.all() == []
    fill_in(monkeypatch, remind="check attendance", when="every weekday at 7")
    tab.add.click()
    saved = shelf.get(1)
    assert saved.repeat == "01234" and saved.when.at > datetime.now() and not saved.is_alarm
    assert rows(tab.table) == [
        ["1", "check attendance", "Every weekday at 7 AM", "Reminder"],
    ]
    tab.table.selectRow(0)
    fill_in(monkeypatch, remind="check it")  # The time in the dialog is one that it understands.
    tab.edit.click()
    assert shelf.get(1) == Reminder("check it", saved.at, "01234")


@pytest.mark.parametrize(
    "when",
    ["today at 11:45 PM", "tomorrow at 7:30 AM", "on Friday at 1 PM", "on January 5 at 8 AM"]
    + ["every weekday at 7 AM", "every Monday and Thursday at 9 AM", "every day at 12 PM"]
    + ["every 30 minutes", "every 2 hours", "on March 3 at 12 AM"],
)
def test_every_time_that_is_shown_can_be_read_again(when):
    now = datetime(2026, 12, 23, 15, 30)
    found, rest = find_when(when, now)
    assert isinstance(found, When) and rest == ""
    again, rest = find_when(say_when(found, now), now)
    assert (again, rest) == (found, "")


def test_the_to_do_list_follows_what_is_said(show, window, database, monkeypatch):
    tab, shelf = show("To-do list"), Shelf(database, NOTES, Note)
    assert fill_in(monkeypatch, note=" ") == []
    tab.add.click()
    assert shelf.all() == []
    fill_in(monkeypatch, note="Buy chalk")
    tab.add.click()
    shelf.add(Note("Call the principal"))  # as if by voice
    window.engine.event.emit(Outcome("done", "Number 2: call the principal."))
    assert rows(tab.table) == [["1", "Buy chalk", ""], ["2", "Call the principal", ""]]
    tab.table.selectRow(0)
    tab.for_chosen[0].click()
    assert rows(tab.table)[0] == ["1", "Buy chalk", "Done"] and tab.table.currentRow() == 0
    assert tab.done.text() == "Not done yet"
    tab.done.click()
    assert tab.done.text() == "Done"
    assert shelf.get(1) == Note("Buy chalk")


def test_classes(show, database, monkeypatch):
    tab, shelf = show("Classes"), Shelf(database, CLASSES, ClassList)
    problems = fill_in(monkeypatch, **{"class": "7B", "students": "Ana\nBen\nAna"})
    tab.add.click()
    assert problems == ["“Ana” is there twice. Add an initial to tell them apart."]
    problems = fill_in(monkeypatch, **{"class": "7B", "students": ""})
    tab.add.click()
    assert problems[0].startswith("Write at least one student")
    for name, students in (("7B", "Ana\n Ben \n\nCarla"), ("8A", "Dan")):
        fill_in(monkeypatch, **{"class": name, "students": students})
        tab.add.click()
    assert rows(tab.table) == [["7B", "3", "0", "In use"], ["8A", "1", "0", ""]]
    shelf.put(1, ClassList("7B", ["Ana", "Ben", "Carla"], ["Ben", "Someone who left"]))
    tab.table.selectRow(1)
    tab.for_chosen[0].click()
    assert database.get(CURRENT_CLASS) == 2
    assert rows(tab.table) == [["7B", "3", "1", ""], ["8A", "1", "0", "In use"]]
    tab.table.selectRow(0)
    fill_in(monkeypatch, students="Ana\nBen")
    tab.edit.click()
    assert shelf.get(1) == ClassList("7B", ["Ana", "Ben"], ["Ben", "Someone who left"])
    problems = fill_in(monkeypatch, **{"class": "8a", "students": "Eve"})
    tab.add.click()
    assert problems == ["There is already one called “8A”."]


def test_saved_texts(show, database, monkeypatch):
    tab, shelf = show("Texts"), Shelf(database, TEXTS, SavedText)
    fill_in(monkeypatch, insert="signature", text="Kind regards,\nAna Cruz\n" + "x" * 200)
    tab.add.click()
    assert shelf.get(1).text.startswith("Kind regards,\nAna Cruz\n")
    ((name, preview),) = rows(tab.table)
    assert name == "signature" and preview.startswith("Kind regards, Ana") and len(preview) == 81


def test_passwords_only_go_to_the_keyring(show, database, monkeypatch):
    keyring = {}
    monkeypatch.setattr(organizer, "save_password", keyring.__setitem__)
    monkeypatch.setattr(organizer, "forget_password", keyring.pop)
    tab, shelf = show("Logins"), Shelf(database, LOGINS, Login)
    problems = fill_in(monkeypatch, name="Gmail", user="ana@example.org")
    tab.add.click()
    assert problems == ["Type the password."] and shelf.all() == []
    fill_in(monkeypatch, name="Gmail", user="ana@example.org", password="s3cret-Word")  # noqa: S106
    tab.add.click()
    login = shelf.get(1)
    assert keyring == {login.key: "s3cret-Word"} and len(login.key) == 32
    assert rows(tab.table) == [["Gmail", "ana@example.org", "In the keyring"]]
    assert "s3cret" not in repr(database.entries(LOGINS))
    tab.table.selectRow(0)
    fill_in(monkeypatch, words="Google Accounts")  # and no new password
    tab.edit.click()
    assert shelf.get(1) == Login("Gmail", "ana@example.org", login.key, "Google Accounts")
    assert keyring == {login.key: "s3cret-Word"}
    tab.table.selectRow(0)
    tab.remove.click()
    assert keyring == {} and shelf.all() == []


def test_a_keyring_that_does_not_work_is_explained(show, database, monkeypatch):
    monkeypatch.setattr(logins, "run_tool", lambda *_, **__: None)
    tab = show("Logins")
    problems = fill_in(monkeypatch, name="Gmail", user="ana", password="x")  # noqa: S106
    tab.add.click()
    assert problems == ["I couldn't use the keyring of this desktop."]
    assert Shelf(database, LOGINS, Login).all() == []
