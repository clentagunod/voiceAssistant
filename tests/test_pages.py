"""The Files, Apps and History pages, used the way a person would."""

import csv
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from voiceassist.actions.apps import OWN_APPS, OwnApp
from voiceassist.actions.files import NumberedFile
from voiceassist.actions.finder import FOUND
from voiceassist.core.assistant import Outcome
from voiceassist.core.commands import Command
from voiceassist.storage.shelf import Entry, Shelf
from voiceassist.ui.app import MainWindow
from voiceassist.ui.apps import OwnAppDialog
from voiceassist.ui.files import FileDialog

HOME, COMMANDS, ACTIONS, FILES_PAGE, APPS, ORGANIZER, MODELS_PAGE, SETTINGS, HISTORY = range(9)


@pytest.fixture
def window(qtbot, database, menu, monkeypatch):
    menu("calculator", Exec="gnome-calculator %U")
    menu("code", Name="Visual Studio Code")
    window = MainWindow(database)
    qtbot.addWidget(window)
    window.show()
    window.carried_out = []
    monkeypatch.setattr(window.engine, "carry_out", lambda *what: window.carried_out.append(what))
    return window


def rows(table):
    return [
        [table.item(y, x).text() for x in range(table.columnCount())]
        for y in range(table.rowCount())
    ]


def answer(monkeypatch, dialog, fill_in):
    """Fill in the real dialog and press its button. `fill_in` gets the dialog."""

    def exec_(self):
        fill_in(self)
        self._try_to_save()
        return self.result()

    monkeypatch.setattr(dialog, "exec", exec_)


# --- Files ----------------------------------------------------------------------------------


@pytest.fixture
def page(window, files):
    window.sidebar.setCurrentRow(FILES_PAGE)
    return window.files


def test_files_are_listed_with_their_numbers(page):
    assert rows(page.table) == [
        ["1", "secret plans.pptx", "Presentation", "Slideshow"],
        ["2", "letter to the principal.odt", "Text document", "As usual"],
        ["3", "grades 7B", "Folder", "As usual"],
        ["4", "https://example.org/private", "Website", "As usual"],
    ]


def test_no_files_yet_is_explained(window):
    window.sidebar.setCurrentRow(FILES_PAGE)
    assert window.files.empty.isVisible() and not window.files.table.isVisible()
    assert not window.files.open.isEnabled()


def test_names_can_be_hidden(page, database):
    page.hide_names.click()
    assert {row[1] for row in rows(page.table)} == {"•" * 12}
    assert page.table.item(0, 1).toolTip() == ""
    page.refresh()
    assert page.hide_names.isChecked()
    page.hide_names.click()
    assert rows(page.table)[0][1] == "secret plans.pptx"


def test_adding_files_a_folder_and_a_website(page, files, monkeypatch, tmp_path):
    (tmp_path / "b.pdf").touch()
    (tmp_path / "more").mkdir()
    chosen = [str(tmp_path / "b.pdf")]
    monkeypatch.setattr("voiceassist.ui.files.choose_files", lambda *_: chosen)
    monkeypatch.setattr("voiceassist.ui.files.choose_folder", lambda *_: str(tmp_path / "more"))
    page._add_files()
    page._add_files()  # The same file twice is still one file.
    page._add_folder()
    for text in ("https://deped.example", "deped.example"):
        monkeypatch.setattr(
            "voiceassist.ui.files.QInputDialog.getText", lambda *_, text=text: (text, True)
        )
        page._add_site()
    assert [Path(e.value.place).name for e in files.all()][4:] == ["b.pdf", "more", "deped.example"]
    assert page.problem.text() == "A web address must start with http:// or https://"


def test_an_unknown_kind_asks_for_an_app(page, tmp_path):
    (tmp_path / "scores.xyz").touch()
    page.add([str(tmp_path / "scores.xyz")])
    assert rows(page.table)[-1] == ["5", "scores.xyz", "File", "Needs an app"]
    assert page.problem.text().startswith("Choose an app for file 5")


def test_two_files_can_swap_their_numbers(page, files, monkeypatch):
    first, third = files.get(1).place, files.get(3).place
    page.table.selectRow(0)
    answer(monkeypatch, FileDialog, lambda dialog: dialog.number.setValue(3))
    page.edit.click()
    assert (files.get(1).place, files.get(3).place) == (third, first)
    page.table.selectRow(0)
    answer(monkeypatch, FileDialog, lambda dialog: dialog.number.setValue(20))
    page.edit.click()
    assert files.get(1) is None and files.get(20).place == third


def test_what_opens_a_file_can_be_chosen(page, files, monkeypatch):
    page.table.selectRow(2)
    answer(monkeypatch, FileDialog, lambda dialog: dialog.opens.setEditText("visual studio code"))
    page.edit.click()
    assert files.get(3).opens == "code"
    assert rows(page.table)[2][3] == "Visual Studio Code"


def test_only_a_real_app_can_be_chosen(qtbot, window, tmp_path):
    dialog = FileDialog(window, Entry(1, NumberedFile(str(tmp_path / "x.xyz"))), {})
    qtbot.addWidget(dialog)
    assert dialog.check() == "This kind of file needs an app. Choose one from the list."
    dialog.opens.setEditText("something else")
    assert dialog.check() == "Choose an app from the list."


def test_open_and_remove(page, window, files, monkeypatch):
    page.table.selectRow(1)
    page.open.click()
    assert window.carried_out == [(Command([], "file.open", "2"),)]
    monkeypatch.setattr("voiceassist.ui.files.confirm", lambda *_: True)
    page.remove.click()
    assert [entry.number for entry in files.all()] == [1, 3, 4]


def test_a_file_that_is_gone_shows_it(page, files):
    Path(files.get(2).place).unlink()
    page.refresh()
    assert rows(page.table)[1][2] == "Not found"


def test_what_was_found_is_only_named_here(page, window, database, files, tmp_path):
    assert not page.found.isVisible()
    found = Shelf(database, FOUND, NumberedFile)
    for name in ("my diary.pdf", "exam answers.odt"):
        (tmp_path / name).touch()
        found.add(NumberedFile(str(tmp_path / name)))
    window.engine.event.emit(Outcome("done", "I found 2 files."))
    assert page.found.isVisible()
    assert [row[:3] for row in rows(page.found.table)] == [
        ["1", "my diary.pdf", "PDF"],
        ["2", "exam answers.odt", "Text document"],
    ]
    page.hide_names.click()
    assert {row[1] for row in rows(page.found.table)} == {"•" * 12}
    page.found.table.selectRow(1)
    page.found.open.click()
    assert window.carried_out == [(Command([], "computer.run", "found open {number}"), 2)]
    page.found.keep.click()
    assert files.get(5).path.name == "exam answers.odt" and len(rows(page.table)) == 5
    (tmp_path / "my diary.pdf").unlink()
    found.remove(2)
    window.engine.event.emit(Outcome("done", "I found one file."))
    assert rows(page.found.table) == [["1", "•" * 12, "PDF", "Not found"]]
    page.found._clear()
    assert not page.found.isVisible() and found.all() == []


def test_a_failed_click_is_explained(page, window):
    window.engine.trouble.emit("I couldn't open that on this computer.")
    assert page.problem.isVisible()
    assert page.problem.text() == "I couldn't open that on this computer."


# --- Apps -----------------------------------------------------------------------------------


@pytest.fixture
def apps(window):
    window.sidebar.setCurrentRow(APPS)
    return window.apps


def test_apps_are_not_allowed_until_ticked(apps, database):
    assert [row[0] for row in rows(apps.table)] == ["Calculator", "Visual Studio Code"]
    apps.table.selectRow(0)
    assert not apps.try_.isEnabled()
    apps.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    assert database.switched_actions() == {"app.open calculator": True}
    assert apps.try_.isEnabled() and not apps.edit.isEnabled()
    apps.search.setText("studio")
    assert [row[0] for row in rows(apps.table)] == ["Visual Studio Code"]
    apps.search.setText("xylophone")
    assert apps.empty.isVisible() and "xylophone" in apps.empty.text()


def test_a_project_can_be_added_changed_and_removed(apps, window, database, monkeypatch, tmp_path):
    def fill_in(dialog):
        dialog.name.setText("open my thesis")
        dialog.app.setEditText("Visual Studio Code")
        dialog.opens.edit.setText(str(tmp_path))

    answer(monkeypatch, OwnAppDialog, fill_in)
    apps._add()
    shelf = Shelf(database, OWN_APPS, OwnApp)
    assert shelf.get(1) == OwnApp("my thesis", "code", str(tmp_path))
    assert rows(apps.table)[0][:2] == ["my thesis", "open my thesis | start my thesis"]
    apps.table.selectRow(0)
    apps.try_.click()
    assert window.carried_out == [(Command([], "app.open", "own-1"),)]
    answer(monkeypatch, OwnAppDialog, lambda dialog: dialog.name.setText("the book"))
    apps.edit.click()
    assert shelf.get(1) == OwnApp("the book", "code", str(tmp_path))
    monkeypatch.setattr("voiceassist.ui.apps.confirm", lambda *_: True)
    apps.table.selectRow(0)
    apps.remove.click()
    assert shelf.all() == []


@pytest.mark.parametrize(
    ("name", "app", "program", "opens", "problem"),
    [
        ("", "", "", "", "What do you want to say"),
        ("my app", "", "", "", "Choose an app or a program."),
        ("my app", "nonsense", "", "", "Choose an app from the list"),
        ("my app", "Calculator", "/usr/bin/true", "", "not both"),
        ("my app", "", "/etc/passwd", "", "That is not a program."),
        ("my app", "", "true", "", "That is not a program."),
        ("my app", "Calculator", "", "/no/such/file", "does not exist"),
        ("my app", "", shutil.which("true"), "", ""),
    ],
)
def test_the_app_dialog_explains_mistakes(window, qtbot, name, app, program, opens, problem):
    dialog = OwnAppDialog(window)
    qtbot.addWidget(dialog)
    dialog.name.setText(name)
    dialog.app.setEditText(app)
    dialog.program.edit.setText(program)
    dialog.opens.edit.setText(opens)
    assert problem in dialog.check()
    assert bool(problem) == bool(dialog.check())


# --- History --------------------------------------------------------------------------------


def test_the_log_can_be_downloaded(window, database, monkeypatch, tmp_path):
    window.sidebar.setCurrentRow(HISTORY)
    page = window.history
    assert page.empty.isVisible() and not page.download.isEnabled()
    database.add_history("go back", "go back", 1.0, "done", voice="Clent", reply="Going back.")
    page.refresh()
    assert rows(page.table)[0][1:] == [
        "Clent",
        "go back",
        "go back",
        "100%",
        "Done",
        "Going back.",
    ]
    asked = []

    def choose(_page, _title, suggested, kinds):
        asked.append(suggested)
        return str(tmp_path / "my log"), kinds.split(";;")[0]

    monkeypatch.setattr("voiceassist.ui.history.QFileDialog.getSaveFileName", choose)
    page.download.click()
    assert Path(asked[0]).name.startswith("voice-assistant-log-20")
    with (tmp_path / "my log.csv").open(encoding="utf-8-sig") as file:
        assert [row["Speaker"] for row in csv.DictReader(file)] == ["Clent"]
    assert page.message.text() == f"Saved 1 entry to {tmp_path / 'my log.csv'}"


def test_a_log_that_cannot_be_saved_is_explained(window, database, monkeypatch):
    database.add_history("go back", "go back", 1.0, "done")
    window.sidebar.setCurrentRow(HISTORY)
    monkeypatch.setattr(
        "voiceassist.ui.history.QFileDialog.getSaveFileName", lambda *_: ("/no/such/x.csv", "")
    )
    window.history.download.click()
    assert window.history.message.text() == "Not saved: No such file or directory"
