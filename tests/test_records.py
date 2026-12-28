"""Attendance and scores by voice: what is saved, what is said aloud, and what nobody may see."""

import re
import zipfile
from datetime import datetime
from types import SimpleNamespace

import pytest

from voiceassist.actions import records as records_module
from voiceassist.actions.attendance import RollCall
from voiceassist.actions.classroom import CLASSES, ClassList
from voiceassist.actions.errors import ActionError
from voiceassist.actions.records import Records
from voiceassist.actions.scores import ScoreEntry
from voiceassist.core.assistant import Heard, ModeChanged, Outcome
from voiceassist.storage.shelf import Shelf

BEN, CARLA, DINO, ELLA = STUDENTS = ["Ben Cruz", "Carla Diaz", "Dino Reyes", "Ella Santos"]
HIDDEN = "•••"


@pytest.fixture
def documents(tmp_path, monkeypatch):
    folder = tmp_path / "Documents"
    folder.mkdir()
    monkeypatch.setattr(records_module, "known_folder", lambda _: folder)
    return folder / "Class records"


@pytest.fixture
def school(database, documents):
    """A class of four on a Monday, and what belongs to it."""
    school = SimpleNamespace(
        now=datetime(2026, 12, 28, 8, 5),
        group=ClassList("7B", STUDENTS),
        records=Records(database),
        documents=documents,
    )
    parts = school.records, lambda: school.group, lambda: school.now
    school.roll_call, school.scores = RollCall(*parts), ScoreEntry(*parts)
    return school


def rows_of(path, sheet):
    """What stands in a sheet, without the empty cells at the end."""
    with zipfile.ZipFile(path) as archive:
        content = archive.read("content.xml").decode()
    table = re.search(rf'table:name="{sheet}">(.*?)</table:table>', content, re.DOTALL)[1]
    rows = re.findall(r"<table:table-row>(.*?)</table:table-row>", table)
    cells = [
        re.findall(r"<table:table-cell[^>]*?(?:/>|>(.*?)</table:table-cell>)", r) for r in rows
    ]
    return [[re.sub(r"<[^>]+>", "", cell) for cell in row] for row in cells]


# --- Attendance -------------------------------------------------------------------------------


def test_a_roll_call(school):
    call = school.roll_call.begin()
    assert call.greeting == "Attendance of 7B, 4 students. Who is absent?"
    assert call.take("Good morning, everybody!") == ""
    assert call.take("Numbers 2 and 4 are absent.") == "2 and 4 are absent."
    assert call.take("Number 3 is late, and number 4 is here.") == "3 is late, and 4 is here."
    assert call.take("Everyone else is here.") == "Everyone else is here."
    (entry,) = school.records.attendance.all()
    assert (entry.value.absent, entry.value.late) == ([CARLA], [DINO])
    assert entry.value.day == "2026-12-28" and entry.value.students == STUDENTS
    assert call.end() == "Saved. 3 of 4 are here, 1 of them late."
    assert [row[:5] for row in rows_of(school.documents / "7B.ods", "Attendance")[:6]] == [
        ["No.", "Student", "Absent", "Late", "Dec 28, 2026"],
        ["1", BEN, "0", "0", "P"],
        ["2", CARLA, "1", "0", "A"],
        ["3", DINO, "0", "1", "L"],
        ["4", ELLA, "0", "0", "P"],
        ["", "Absent", "", "", "1"],
    ]


@pytest.mark.parametrize(
    "answer", ["Nobody.", "No one.", "Everyone's here.", "Perfect attendance."]
)
def test_everyone_is_here(school, answer):
    call = school.roll_call.begin()
    assert call.take(answer) == "Everyone is here."
    assert call.end() == "Saved. All 4 are here."


def test_nobody_only_answers_the_first_question(school):
    call = school.roll_call.begin()
    call.take("4")
    assert call.take("Nobody.") == ""  # It may be for the class, and must not take 4 back.
    assert school.records.attendance.all()[0].value.absent == [ELLA]


def test_without_an_answer_nothing_is_saved(school):
    call = school.roll_call.begin()
    assert call.end().startswith("I saved nothing, because you marked nobody")
    assert school.records.attendance.all() == [] and not school.documents.exists()


def test_everything_can_be_taken_back(school):
    call = school.roll_call.begin()
    call.take("Numbers 2 and 4 are absent")
    call.take("Everyone is here")
    assert call.do("undo") == "I took that back."
    assert school.records.attendance.all()[0].value.absent == [CARLA, ELLA]
    call.do("undo")
    assert school.records.attendance.all() == []
    with pytest.raises(ActionError, match="nothing to take back"):
        call.do("undo")
    with pytest.raises(ActionError, match="doesn't work right now"):
        call.do("newline")


def test_who_is_not_on_the_list_is_asked_again(school):
    call = school.roll_call.begin()
    with pytest.raises(ActionError, match="There is no number 5. Please say that again"):
        call.take("Numbers 4 and 5 are absent")
    assert school.records.attendance.all() == []  # not half of it


def test_somebody_comes_later_on_the_same_day(school):
    school.roll_call.begin().take("Numbers 2 and 4 are absent")
    school.now = datetime(2026, 12, 28, 9, 0)
    call = school.roll_call.begin()
    assert call.greeting == "Attendance of 7B, 4 students. 2 of 4 are here. What has changed?"
    assert call.run("late", "4") == "4 is late."  # also without the mode
    assert call.run("say", None) == "Absent: Carla Diaz. Late: Ella Santos."
    assert call.take("Who was absent?") == call.run("say", None)
    with pytest.raises(ActionError, match="Say the numbers"):
        call.run("absent", "Ben Cruz")
    school.now = datetime(2026, 12, 29, 8, 5)
    with pytest.raises(ActionError, match="no attendance of 7B today yet"):
        call.run("say", None)
    assert call.begin().greeting.endswith("Who is absent?")
    call.take("Number 1")
    assert [entry.value.absent for entry in school.records.attendance.all()] == [[CARLA], [BEN]]


def test_who_joins_later_gets_nothing_that_belongs_to_others(school):
    """Records keep names, as the numbers of all others change."""
    school.roll_call.begin().take("Number 1 is absent")
    school.scores.begin("quiz 1 out of 10").take("Number 1 has 9")
    school.group = ClassList("7B", ["Ana Abad", *STUDENTS[:3]])  # Ella has left the class.
    school.now = datetime(2026, 12, 29, 8, 5)
    school.roll_call.begin().take("Number 1 is absent")
    path = school.records.write(school.group)
    assert [row[:6] for row in rows_of(path, "Attendance")[:6]] == [
        ["No.", "Student", "Absent", "Late", "Dec 28, 2026", "Dec 29, 2026"],
        ["1", "Ana Abad", "1", "0", "", "A"],
        ["2", BEN, "1", "0", "A", "P"],
        ["3", CARLA, "0", "0", "P", "P"],
        ["4", DINO, "0", "0", "P", "P"],
        ["", ELLA, "0", "0", "P", ""],
    ]
    scores = {row[1]: row[3] for row in rows_of(path, "Scores")[3:]}
    assert scores == {"Ana Abad": "", BEN: "9", CARLA: "", DINO: "", "Average": "9"}


# --- Scores -----------------------------------------------------------------------------------


def test_scores_of_a_quiz(school):
    entry = school.scores.begin("quiz 3")
    assert entry.greeting == "Quiz 3 of 7B. Out of how many points?"
    with pytest.raises(ActionError, match="Out of how many points"):
        entry.take("Number 2 has 18")
    assert entry.take("20 items") == "Out of 20. Go ahead."
    assert entry.take("Please be quiet.") == ""
    assert entry.take("Number 2 has 18.") == "2 has 18."
    assert entry.take("Number 3.") == ""
    assert entry.take("Fifteen and a half.") == "3 has 15.5."  # after a pause
    assert entry.take("Number 2 has 17") == "2 has 17 now, not 18."
    assert entry.take("Who is missing?") == "1 and 4 have none."
    assert entry.do("undo") == "2 has 18 again."
    assert entry.take("Numbers 1 and 4 have 20") == "1 has 20. 4 has 20."
    assert entry.do("undo") == "4 has no score now. 1 has no score now."
    assert entry.take("Number 1 has a perfect score") == "1 has 20."
    assert entry.take("Number 1 is absent") == "1 has no score."
    assert entry.end() == (
        "Saved. 2 scores, and 2 students without one. The average is 16.8 of 20."
    )
    (sheet,) = school.records.scores.all()
    assert sheet.value.scores == {CARLA: 18, DINO: 15.5} and sheet.value.day == "2026-12-28"
    assert [row[:4] for row in rows_of(school.documents / "7B.ods", "Scores")] == [
        ["No.", "Student", "Average", "Quiz 3"],
        ["", "Date", "", "Dec 28, 2026"],
        ["", "Points possible", "", "20"],
        ["1", BEN, "", ""],
        ["2", CARLA, "0.9", "18"],
        ["3", DINO, "0.775", "15.5"],
        ["4", ELLA, "", ""],
        ["", "Average", "0.8375", "16.75"],
    ]


def test_scores_that_cannot_be_are_asked_again(school):
    entry = school.scores.begin("Quiz three, out of twenty.")
    assert entry.greeting == "Quiz three of 7B, out of 20. Go ahead."
    for said, problem in (
        ("Number 2 has 25", "25 is more than 20"),
        ("Number 5 has 12", "There is no number 5"),
        ("Number 5", "There is no number 5"),
        ("Number 1 has 12 and number 2 has 21", "21 is more than 20"),
    ):
        with pytest.raises(ActionError, match=problem):
            entry.take(said)
    assert school.records.scores.all() == []
    assert entry.end() == "There are no scores yet, so nothing was saved."


def test_one_score_is_not_given_away_by_the_average(school):
    entry = school.scores.begin("quiz 3 out of 20")
    entry.take("Number 2 has 18")
    assert entry.end() == "Saved. 1 score, and 3 students without one."


def test_a_quiz_can_be_continued(school):
    school.scores.begin("quiz 3 out of 20").take("Number 2 has 18")
    entry = school.scores.begin("quiz three")
    assert entry.greeting == "Quiz 3 of 7B, out of 20. 1 score so far. Go ahead."
    assert school.scores.begin("quiz 3 out of 25").greeting.startswith("Quiz 3 of 7B, out of 25.")
    with pytest.raises(ActionError, match="Somebody already has more than 10"):
        school.scores.begin("quiz 3 out of 10")
    assert school.scores.begin("quiz 4").greeting == "Quiz 4 of 7B. Out of how many points?"
    with pytest.raises(ActionError, match="Say what the scores are for"):
        school.scores.begin("...")


# --- The spreadsheet --------------------------------------------------------------------------


def test_a_changed_or_open_spreadsheet_is_left_alone(school):
    school.roll_call.begin().take("Number 1 is absent")
    first = school.records.write(school.group)
    assert school.records.write(school.group) == first  # nobody touched it
    with zipfile.ZipFile(first, "w") as archive:  # as if it had been saved by LibreOffice
        archive.writestr("meta.xml", "<meta:generator>LibreOffice</meta:generator>")
    changed = first.read_bytes()
    second = school.records.write(school.group)
    assert second.name == "7B (2).ods" and first.read_bytes() == changed
    second.with_name(".~lock.7B (2).ods#").touch()  # It is open in LibreOffice.
    assert school.records.write(school.group).name == "7B (3).ods"


def test_two_classes_never_share_a_spreadsheet(school):
    school.group = ClassList("7/B", STUDENTS)
    school.roll_call.begin().take("Number 1 is absent")
    first = school.records.write(school.group)
    school.group = ClassList("7:B", STUDENTS)
    school.roll_call.begin().take("Number 2 is absent")
    second = school.records.write(school.group)
    assert [first.name, second.name] == ["7-B.ods", "7-B (2).ods"]


def test_a_full_disk_loses_no_record(school, monkeypatch):
    def fail(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr(records_module, "write_spreadsheet", fail)
    call = school.roll_call.begin()
    call.take("Number 1 is absent")
    problem = "I couldn't write the spreadsheet. Is the disk full?"
    assert call.end() == f"Saved. 3 of 4 are here. {problem}"
    entry = school.scores.begin("quiz 1 out of 10")
    entry.take("Numbers 1 and 2 have 9")
    assert entry.end().endswith(f"The average is 9 of 10. {problem}")
    assert len(school.records.attendance.all()) == len(school.records.scores.all()) == 1


def test_a_new_name_changes_the_records_too(school):
    school.roll_call.begin().take("Number 1 is absent")
    school.scores.begin("quiz 1 out of 10").take("Number 1 has 9")
    school.records.rename_student("7B", BEN, "Benjamin Cruz")
    school.records.rename_student("8A", CARLA, "Somebody else")  # in another class
    school.records.rename_class("7B", "8B")
    (attendance,), (scores,) = school.records.attendance.all(), school.records.scores.all()
    assert attendance.value.class_name == scores.value.class_name == "8B"
    assert attendance.value.students == ["Benjamin Cruz", CARLA, DINO, ELLA]
    assert attendance.value.absent == ["Benjamin Cruz"]
    assert scores.value.scores == {"Benjamin Cruz": 9}


# --- Together with the assistant --------------------------------------------------------------


@pytest.fixture
def classes(database, documents):
    shelf = Shelf(database, CLASSES, ClassList)
    shelf.add(ClassList("7B", STUDENTS))
    return shelf


def shown(events):
    """Every word that the window got."""
    told = [event for event in events if isinstance(event, Heard | Outcome)]
    return " ".join(event.text if isinstance(event, Heard) else event.message for event in told)


def remembered(database):
    return " ".join(f"{e.heard} {e.phrase} {e.reply}" for e in database.history())


def test_attendance_with_the_assistant(teacher, classes, database, documents):
    events = teacher.say("Ana, take attendance.")
    assert teacher.speaker.said[-1] == "Attendance of 7B, 4 students. Who is absent?"
    assert any(isinstance(e, ModeChanged) and "Attendance of 7B" in e.explanation for e in events)
    assert shown(teacher.say("Numbers 2 and 4 are absent.")) == f"{HIDDEN} {HIDDEN}"
    assert teacher.speaker.said[-1] == "2 and 4 are absent."
    assert shown(teacher.say("Number 9 is absent.")) == f"{HIDDEN} {HIDDEN}"  # also the problems
    assert teacher.speaker.said[-1].startswith("There is no number 9")
    assert shown(teacher.say("Who is absent?")) == f"{HIDDEN} {HIDDEN}"
    assert teacher.speaker.said[-1] == "Absent: Carla Diaz, Ella Santos."
    before = list(teacher.speaker.said)
    teacher.say("Number 1 is absent.", by="")  # a student
    teacher.say("Number 1 is absent.", by="Jonah")  # who only helps with the slides
    teacher.say("Please open your books on page 12.")
    assert teacher.speaker.said == before
    assert HIDDEN in shown(teacher.say("Scratch that."))
    assert teacher.speaker.said[-1] == "I took that back."
    teacher.say("Number 3 is absent.")
    teacher.say("Done.")
    assert teacher.speaker.said[-1] == "Saved. 3 of 4 are here."
    assert (documents / "7B.ods").exists()
    known = remembered(database)
    assert not re.search(r"Carla|Ella|\b[1-4] (?:is|are) absent|Numbers? \d", known), known


def test_a_late_student_needs_no_roll_call(teacher, classes, database):
    teacher.say("Ana, numbers 2 and 4 are absent.")
    assert teacher.speaker.said[-1] == "2 and 4 are absent."
    teacher.say("Ana, number 4 is here now.")
    assert teacher.speaker.said[-1] == "4 is here."
    teacher.say("Ana, who is absent?")
    assert teacher.speaker.said[-1] == "Absent: Carla Diaz."
    teacher.say("Ana, Ben Cruz is absent.")
    assert teacher.speaker.said[-1].startswith("Say the numbers")
    known = remembered(database).replace("such as “number 4 is absent”", "")
    assert not re.search(r"Carla|Ben|[24]", known), known


def test_scores_with_the_assistant(teacher, classes, database, documents):
    teacher.say("Ana, enter scores for quiz 3.")
    assert teacher.speaker.said[-1] == "Quiz 3 of 7B. Out of how many points?"
    teacher.say("20.")
    for said, answer in (
        ("Number 2 has 18.", "2 has 18."),
        ("Number 2 has 25.", "25 is more than 20. Please say that again."),
        ("Number 3 has 11.", "3 has 11."),
    ):
        assert shown(teacher.say(said)) == f"{HIDDEN} {HIDDEN}"
        assert teacher.speaker.said[-1] == answer
    assert shown(teacher.say("Scratch that.")).count("11") == 0
    assert teacher.speaker.said[-1] == "3 has no score now."
    teacher.say("Number 3 has 12.")
    events = teacher.say("Done.")
    summary = "Saved. 2 scores, and 2 students without one. The average is 15 of 20."
    assert summary in shown(events) and teacher.speaker.said[-1] == summary
    known = remembered(database)
    assert not re.search(r"\b(?:18|25|11|12)\b|has", known), known


def test_the_scores_need_a_name(teacher, classes):
    teacher.say("Ana, enter scores.")
    assert teacher.speaker.said[-1] == "What are the scores for? An example: quiz 3."
    teacher.say("The unit test, out of 50")
    assert teacher.speaker.said[-1] == "The unit test of 7B, out of 50. Go ahead."


def test_only_a_trusted_voice_may_do_this(teacher, classes, database):
    for said in (
        "take attendance",
        "enter scores for quiz 3",
        "who is absent",
        "open the class record",
    ):
        teacher.say(f"Ana, {said}.", by="Mia")
        assert teacher.speaker.said[-1].startswith("Mia may not do that"), said
    assert teacher.assistant.runner.mode is None


def test_it_ends_by_itself_and_saves(teacher, classes, documents):
    teacher.say("Ana, take attendance.")
    teacher.say("Number 2 is absent.")
    teacher.assistant.test.clock.now += 5 * 60 + 1
    assert teacher.assistant._leave_idle_mode(SimpleNamespace(is_speaking=False))
    assert teacher.speaker.said[-1] == (
        "It was quiet for a while, so I stopped. Saved. 3 of 4 are here."
    )
    assert (documents / "7B.ods").exists()


def test_without_a_class_it_says_what_is_missing(teacher, documents):
    for said in ("take attendance", "enter scores for quiz 3", "show the class list"):
        teacher.say(f"Ana, {said}.")
        assert (
            teacher.speaker.said[-1] == "There is no class list yet. Add one on the Organizer page."
        )
    assert teacher.assistant.runner.mode is None


def test_opening_the_spreadsheet(teacher, classes, documents, monkeypatch):
    opened = []
    monkeypatch.setattr("voiceassist.actions.computer.desktop_open", opened.append)
    teacher.say("Ana, open the class record.")
    assert teacher.speaker.said[-1] == "There are no records of 7B yet." and opened == []
    teacher.say("Ana, number 2 is absent.")
    teacher.say("Ana, open the class record.")
    assert opened == [str(documents / "7B.ods")]
