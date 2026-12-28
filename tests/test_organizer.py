"""The Organizer page, used the way a person would."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTime

from test_pages import ORGANIZER, answer, rows
from voiceassist.actions import logins
from voiceassist.actions.classroom import CLASSES, CURRENT_CLASS, ClassList
from voiceassist.actions.keyboard import TEXTS, SavedText
from voiceassist.actions.logins import LOGINS, Login
from voiceassist.actions.notes import NOTES, Note
from voiceassist.actions.records import ATTENDANCE, SCORES, Attendance, ScoreSheet
from voiceassist.actions.reminders import REMINDERS, Reminder
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.actions.timetable import TIMETABLE, Lesson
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

    monkeypatch.setattr(organizer, "confirm", lambda _, question, *__: not asked.append(question))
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


def test_every_tab_explains_itself_while_it_is_empty(show, window):
    names = [window.organizer.tabs.tabText(i) for i in range(window.organizer.tabs.count())]
    assert len(names) == 9
    for name in names:
        tab = show(name)
        assert tab.empty.isVisible() and tab.empty.text() and not tab.table.isVisible()
        assert "Ana" in tab.explanation.text()
        # What was learned, and the records, can only come from what was said.
        assert tab.add.isVisible() == (name not in ("Records", "Learned"))
        assert not any(button.isEnabled() for button in tab.for_chosen)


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


BEN, CARLA, DINO = STUDENTS = ["Ben Cruz", "Carla Diaz", "Dino Reyes"]


@pytest.fixture
def school(database, tmp_path, monkeypatch):
    """A class with a lesson, attendance and scores."""
    monkeypatch.setattr("voiceassist.actions.records.known_folder", lambda _: tmp_path)
    shelves = SimpleNamespace(
        classes=Shelf(database, CLASSES, ClassList),
        timetable=Shelf(database, TIMETABLE, Lesson),
        attendance=Shelf(database, ATTENDANCE, Attendance),
        scores=Shelf(database, SCORES, ScoreSheet),
        spreadsheet=tmp_path / "Class records" / "7B.ods",
    )
    shelves.classes.add(ClassList("7B", STUDENTS))
    shelves.timetable.add(Lesson("7B", "0", "08:00", "09:00"))
    shelves.attendance.add(Attendance("7B", "2026-12-21", STUDENTS, [BEN], [CARLA]))
    shelves.scores.add(ScoreSheet("7B", "Quiz 1", "2026-12-22", 20, {BEN: 18}))
    return shelves


def test_a_class_with_a_new_name_keeps_its_records(show, school, monkeypatch):
    tab = show("Classes")
    tab.table.selectRow(0)
    fill_in(monkeypatch, **{"class": "8B", "students": "Benjamin Cruz\nCarla Diaz\nDino Reyes"})
    tab.edit.click()
    (question,) = show.asked
    assert question.startswith("“Ben Cruz” is now “Benjamin Cruz”. Is that the same person")
    assert school.attendance.get(1).class_name == school.scores.get(1).class_name == "8B"
    assert school.attendance.get(1).absent == ["Benjamin Cruz"]
    assert school.scores.get(1).scores == {"Benjamin Cruz": 18}
    assert school.timetable.get(1).class_name == "8B"


@pytest.mark.parametrize(
    ("students", "asks"),
    [
        (["Ana Abad", *STUDENTS], False),  # one more
        ([BEN, CARLA], False),  # one less
        ([DINO, BEN, CARLA], False),  # in another order
        (["Eva Lim", CARLA, DINO], True),
        (["Eva Lim", "Gil Tan", "Hana Uy", "Ian Go"], False),  # another class
    ],
)
def test_other_students_never_get_old_records(show, school, monkeypatch, students, asks):
    asked = []
    monkeypatch.setattr(organizer, "confirm", lambda _, question, *__: bool(asked.append(question)))
    tab = show("Classes")
    tab.table.selectRow(0)
    fill_in(monkeypatch, students="\n".join(students))
    tab.edit.click()
    assert bool(asked) == asks and school.classes.get(1).students == students
    assert school.attendance.get(1).absent == [BEN] and school.scores.get(1).scores == {BEN: 18}


def test_the_class_in_use_follows_the_timetable(show, database, school):
    school.classes.add(ClassList("8A", ["Eva Lim"]))
    tab = show("Classes")
    assert [row[-1] for row in rows(tab.table)] == ["In use", ""]
    tab.table.selectRow(1)
    tab.for_chosen[0].click()  # "Use this class"
    assert [row[-1] for row in rows(tab.table)] == ["", "In use"]


# --- The timetable ----------------------------------------------------------------------------


def lesson(monkeypatch, days="", begins="08:00", ends="09:00", offer="", **texts):
    """Fills in a lesson and saves it. Returns what was wrong."""
    problems = []

    def type_(dialog):
        fields = dialog.fields
        for i in range(7):
            fields["Days"].itemAt(i).widget().setChecked(str(i) in days)
        fields["Begins at"].setTime(QTime.fromString(begins, "HH:mm"))
        fields["Ends at"].setTime(QTime.fromString(ends, "HH:mm"))
        fields["Class"].setCurrentText(texts.get("name", "7B"))
        fields["About (optional)"].setText(texts.get("about", ""))
        fields["When it begins, offer"].choose(offer)
        problems.append(dialog.check())

    answer(monkeypatch, EntryDialog, type_)
    return problems


def test_lessons_are_checked_before_they_are_saved(show, school, monkeypatch):
    tab = show("Timetable")
    for wrong, problem in (
        ({"name": "", "days": "0"}, "Which class is it?"),
        ({"days": ""}, "Tick at least one day."),
        ({"days": "1", "begins": "10:00", "ends": "10:00"}, "It has to end after it begins."),
        ({"name": "8A", "days": "01", "begins": "08:59", "ends": "09:30"}, "7B is on at the same"),
    ):
        problems = lesson(monkeypatch, **wrong)
        tab.add.click()
        assert problems[0].startswith(problem) and len(school.timetable.all()) == 1
    lesson(monkeypatch, name=" 7b ", days="13", begins="13:00", ends="14:30", about="Room  3")
    tab.add.click()
    assert school.timetable.get(2) == Lesson("7B", "13", "13:00", "14:30", "Room 3")
    assert rows(tab.table) == [
        ["7B", "Mon", "8 AM to 9 AM", "", ""],
        ["7B", "Tue, Thu", "1 PM to 2:30 PM", "Room 3", ""],
    ]


def test_a_lesson_can_be_changed_and_removed(show, database, school, monkeypatch):
    Shelf(database, ROUTINES, Routine).add(Routine("Start class", ["next slide"]))
    tab = show("Timetable")
    tab.table.selectRow(0)
    lesson(monkeypatch, days="0", begins="08:30", ends="09:30", offer="Start class")
    tab.edit.click()  # It may overlap with what it was before.
    assert school.timetable.get(1) == Lesson("7B", "0", "08:30", "09:30", "", "Start class")
    routines = show("Routines")
    routines.table.selectRow(0)
    fill_in(monkeypatch, when="Begin the lesson")
    routines.edit.click()
    assert school.timetable.get(1).routine == "Begin the lesson"  # follows its new name
    routines.table.selectRow(0)
    routines.remove.click()
    tab = show("Timetable")
    assert rows(tab.table)[0][-1] == "Begin the lesson (is gone)"
    tab.table.selectRow(0)
    tab.remove.click()
    assert show.asked[-1] == "Remove 7B on Mon at 8:30 AM?" and school.timetable.all() == []


# --- Attendance and scores --------------------------------------------------------------------


def edit_record(monkeypatch, tab, row, change):
    """Opens the dialog of this row and changes something in it. Returns what was wrong."""
    problems = []

    def change_and_check(dialog):
        change(dialog)
        problems.append(dialog.check())

    answer(monkeypatch, EntryDialog, change_and_check)
    tab.table.selectRow(row)
    tab.edit.click()
    return problems[0]


def test_records_only_show_how_many(show, school):
    tab = show("Records")
    assert rows(tab.table) == [
        ["7B", "Quiz 1", "Dec 22, 2026", "1 score, out of 20"],
        ["7B", "Attendance", "Dec 21, 2026", "1 absent, 1 late"],
    ]


def test_a_mistake_in_the_attendance_can_be_corrected(show, school, monkeypatch):
    tab = show("Records")

    def change(dialog):
        students = dialog.fields["Students"]
        assert [students.verticalHeaderItem(y).text() for y in range(3)] == STUDENTS
        boxes = [students.cellWidget(y, 0) for y in range(3)]
        assert [box.currentText() for box in boxes] == ["Absent", "Late", "Here"]
        boxes[0].choose("here")
        boxes[2].choose("absent")

    assert edit_record(monkeypatch, tab, 1, change) == ""
    assert school.attendance.get(1) == Attendance("7B", "2026-12-21", STUDENTS, [DINO], [CARLA])
    assert school.spreadsheet.exists() and not tab.problem.isVisible()


def test_scores_can_be_corrected(show, school, monkeypatch):
    school.classes.put(1, ClassList("7B", ["Ana Abad", CARLA]))  # Ben and Dino have left.
    school.scores.add(ScoreSheet("7B", "Quiz 2", "2026-12-20", 10, {BEN: 9}))
    tab = show("Records")

    def write(points=(), **texts):
        def change(dialog):
            students = dialog.fields["Students"]
            names = [students.verticalHeaderItem(y).text() for y in range(students.rowCount())]
            assert names == ["Ana Abad", CARLA, BEN]
            for y, text in points:
                students.item(y, 0).setText(text)
            for name, text in texts.items():
                dialog.fields[name.capitalize().replace("_", " ")].setText(text)

        return edit_record(monkeypatch, tab, 0, change)

    assert write([(0, "lots")]) == "The points of Ana Abad must be a number, such as 9.5."
    assert write([(0, "-3")]).startswith("The points of Ana Abad must be a number")
    assert write(points_possible="0").startswith("How many points were possible?")
    assert write(name="  ") == "Give it a name, such as Quiz 3."
    assert write(name="quiz two") == "There is already one called “Quiz 2”."
    assert school.scores.get(1) == ScoreSheet("7B", "Quiz 1", "2026-12-22", 20, {BEN: 18})
    # A comma is fine, and so is more than possible, as there are extra points sometimes.
    assert write([(0, "17,5"), (1, "22"), (2, "")], name="First quiz") == ""
    changed = ScoreSheet("7B", "First quiz", "2026-12-22", 20, {"Ana Abad": 17.5, CARLA: 22})
    assert school.scores.get(1) == changed


def test_records_can_be_removed_but_the_spreadsheet_stays(show, school):
    tab = show("Records")
    tab.table.selectRow(0)
    tab.remove.click()
    assert show.asked == ["Remove “Quiz 1” of 7B from Dec 22, 2026?"]
    assert school.scores.all() == [] and school.spreadsheet.exists()
    assert not tab.problem.isVisible()
    tab.table.selectRow(0)
    tab.remove.click()
    assert school.attendance.all() == [] and tab.empty.isVisible()
    assert "The spreadsheet of 7B is still in Documents/Class records" in tab.problem.text()


def test_the_spreadsheet_opens_from_the_window(show, school, monkeypatch):
    opened = []
    monkeypatch.setattr(organizer, "desktop_open", opened.append)
    tab = show("Records")
    tab.table.selectRow(0)
    tab.for_chosen[0].click()
    assert opened == [str(school.spreadsheet)]

    def fail(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr("voiceassist.actions.records.write_spreadsheet", fail)
    tab.for_chosen[0].click()
    assert tab.problem.text() == "I couldn't write the spreadsheet. Is the disk full?"
    assert len(opened) == 1


def test_the_records_follow_what_is_said(show, window, school):
    tab = show("Records")
    school.attendance.add(Attendance("7B", "2026-12-28", STUDENTS))
    window.engine.event.emit(Outcome("done", "•••"))
    assert rows(tab.table)[0] == ["7B", "Attendance", "Dec 28, 2026", "0 absent, 0 late"]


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
