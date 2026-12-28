"""The timetable: what comes next, whose list is used, and the routine that is offered."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from voiceassist.actions.classroom import Classes, ClassList
from voiceassist.actions.errors import ActionError
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.actions.timetable import TIMETABLE, Lesson, Timetable, overlapping
from voiceassist.core.assistant import Outcome
from voiceassist.storage.shelf import Shelf

MONDAY = datetime(2026, 12, 28)
SCIENCE = Lesson("7B", "024", "08:00", "09:00", "Science, room 12", "start class")
MATH = Lesson("8A", "02", "09:00", "10:00", "Math")
CLUB = Lesson("Chess club", "4", "15:30", "16:30")


@pytest.fixture
def wall():
    """A clock, that `at` sets to a time on one of the days after Monday."""
    wall = SimpleNamespace(now=MONDAY)

    def at(hour, minute=0, day=0, second=0):
        wall.now = MONDAY.replace(day=28 + day, hour=hour, minute=minute, second=second)

    wall.at = at
    return wall


@pytest.fixture
def lessons(database):
    shelf = Shelf(database, TIMETABLE, Lesson)
    for lesson in (MATH, CLUB, SCIENCE):  # in no order
        shelf.add(lesson)
    return shelf


@pytest.fixture
def timetable(database, lessons, wall):
    return Timetable(database, lambda: wall.now)


@pytest.mark.parametrize(
    ("when", "what", "answer"),
    [
        ((7, 30), "next", "Next is 7B, Science, room 12, today at 8 AM, in 30 minutes."),
        ((7, 30), "now", "You have no class right now. Next is 7B, Science, room 12, today at"),
        ((8, 0), "now", "7B, Science, room 12, until 9 AM."),
        ((8, 59), "next", "Next is 8A, Math, today at 9 AM, in 1 minute."),
        ((9, 0), "now", "8A, Math, until 10 AM."),
        ((10, 0), "next", "Next is 7B, Science, room 12, on Wednesday at 8 AM."),
        ((17, 0, 3), "next", "Next is 7B, Science, room 12, tomorrow at 8 AM."),
        (
            (7, 0),
            "today",
            "You have 2 classes today: 7B, Science, room 12 at 8 AM; and 8A, Math at",
        ),
        ((7, 0, 1), "today", "You have no classes today."),
    ],
)
def test_what_comes_when(timetable, wall, when, what, answer):
    wall.at(*when)
    assert timetable.do(what, None).startswith(answer)


@pytest.mark.parametrize(
    ("day", "answer"),
    [
        ("on Friday", "You have 2 classes on Friday: 7B, Science, room 12 at 8 AM; and Chess club"),
        ("tomorrow", "You have no classes tomorrow."),
        ("Wednesday", "You have 2 classes on Wednesday"),
    ],
)
def test_what_is_on_another_day(timetable, wall, day, answer):
    wall.at(7)
    assert timetable.do("day", day).startswith(answer)


def test_what_is_no_day_is_asked_again(timetable):
    for said in ("in the gym", "every Monday", "on Monday with 7B"):
        with pytest.raises(ActionError, match="Say a day"):
            timetable.do("day", said)


def test_an_empty_timetable_says_where_to_fill_it_in(database, wall):
    for what in ("next", "now", "today"):
        with pytest.raises(ActionError, match="timetable is empty. Fill it in on the Organizer"):
            Timetable(database, lambda: wall.now).do(what, None)


def test_only_what_is_on_together_overlaps():
    assert overlapping(Lesson("9C", "2", "08:30", "09:30"), [CLUB, SCIENCE]) == SCIENCE
    assert overlapping(Lesson("9C", "0", "10:00", "11:00"), [SCIENCE, MATH]) is None  # after it
    assert overlapping(Lesson("9C", "13", "08:00", "09:00"), [SCIENCE, MATH]) is None  # other days


# --- The class that is meant ------------------------------------------------------------------


@pytest.fixture
def classes(database, lessons, wall):
    classes = Classes(database, lambda: wall.now)
    for name in ("9C", "7B", "8A"):
        classes.shelf.add(ClassList(name, ["Ben Cruz"]))
    return classes


@pytest.mark.parametrize(
    ("when", "name"),
    [
        ((7, 49), "Chess club"),  # the last one on Friday, but there is no such list
        ((7, 50), "7B"),  # A few minutes before, it is time to get ready.
        ((8, 30), "7B"),
        ((8, 55), "7B"),  # The next one has to wait until this one is over.
        ((9, 0), "8A"),
        ((14, 0), "8A"),  # There may still be scores to enter after the lesson.
        ((14, 0, 1), "8A"),
        ((8, 0, 2), "7B"),
    ],
)
def test_the_timetable_knows_whose_list_is_meant(classes, wall, when, name):
    wall.at(*when)
    assert classes.current().value.name == ("9C" if name == "Chess club" else name)


def test_a_class_that_was_chosen_counts_until_the_next_lesson(classes, wall):
    wall.at(8, 30)
    classes.use(1)
    assert classes.current().value.name == "9C"
    wall.at(8, 59)
    assert classes.current().value.name == "9C"
    wall.at(9)
    assert classes.current().value.name == "8A"


def test_without_a_timetable_the_choice_counts(database, wall):
    classes = Classes(database, lambda: wall.now)
    with pytest.raises(ActionError, match="no class list yet"):
        classes.current()
    for name in ("9C", "7B"):
        classes.shelf.add(ClassList(name, ["Ben Cruz"]))
    assert classes.current().value.name == "9C"
    classes.use(2)
    wall.at(23, day=3)
    assert classes.current().value.name == "7B"


# --- The offer when a lesson begins -----------------------------------------------------------


def test_a_lesson_is_offered_once_when_it_begins(database, lessons, wall):
    wall.at(7, 59)
    timetable = Timetable(database, lambda: wall.now)
    assert timetable.due() is None
    wall.at(8, 0, second=2)
    assert timetable.due() == SCIENCE
    for minute in range(1, 60):
        wall.at(8, minute)
        assert timetable.due() is None
    wall.at(9, 0, second=1)
    assert timetable.due() is None  # Math has no routine.


def test_a_lesson_that_began_a_while_ago_is_not_offered(database, lessons, wall):
    wall.at(7, 59)
    timetable = Timetable(database, lambda: wall.now)
    wall.at(8, 4)  # The computer was asleep.
    assert timetable.due() is None
    wall.at(8, 0, day=2, second=30)
    assert timetable.due() == SCIENCE
    wall.at(8, 0, day=2)
    assert Timetable(database, lambda: wall.now).due() is None  # It was started in the lesson.


@pytest.fixture
def lesson_begins(teacher, database, lessons, wall):
    """Tells what the assistant says when the lesson with a routine begins."""
    Shelf(database, ROUTINES, Routine).add(Routine("start class", ["show the timer"]))
    teacher.assistant.load(teacher.assistant._own)
    timetable = Timetable(database, lambda: wall.now)
    wall.at(7, 59)
    timetable._offered = wall.now
    teacher.assistant.runner._computer.timetable = timetable
    ran = teacher.ran = []
    teacher.assistant.runner._computer._abilities.carry_out = lambda step: ran.append(step) or ""

    def begins():
        wall.at(8, 0, second=5)
        teacher.events.clear()
        teacher.assistant._remind()
        return [event.message for event in teacher.events if isinstance(event, Outcome)]

    return begins


def test_a_yes_starts_the_routine(teacher, lesson_begins):
    assert lesson_begins() == ["It is time for 7B. Should I start class?"]
    assert teacher.speaker.said[-1] == "It is time for 7B. Should I start class?"
    teacher.say("Yes.")
    assert teacher.ran == ["show the timer"]


def test_a_no_or_nothing_leaves_it(teacher, lesson_begins):
    lesson_begins()
    teacher.say("No.")
    assert teacher.speaker.said[-1] == "Okay, never mind."
    teacher.say("Yes.")
    assert teacher.ran == []


def test_the_class_cannot_answer_for_the_teacher(teacher, lesson_begins):
    lesson_begins()
    teacher.say("Yes.", by="")
    assert teacher.ran == []
    teacher.say("Yes.", by="Jonah")  # who only helps with the slides
    assert teacher.ran == [] and teacher.speaker.said[-1].startswith("Jonah may only control")


def test_while_it_does_something_else_it_only_tells(teacher, lesson_begins, tmp_path, monkeypatch):
    monkeypatch.setattr("voiceassist.actions.lesson_notes.known_folder", lambda _: tmp_path)
    teacher.say("Ana, take notes.")
    assert lesson_begins() == ["It is time for 7B. Say “Ana, start class”."]
    teacher.say("Yes, that is right.")
    assert teacher.ran == []
    teacher.say("Ana, start class.")
    assert teacher.ran == ["show the timer"]


def test_asleep_it_only_tells(teacher, lesson_begins):
    teacher.assistant._is_asleep = True
    assert lesson_begins() == ["It is time for 7B. Say “Ana, start class”."]
    assert not teacher.assistant._is_attentive()


def test_a_routine_that_is_gone_is_not_offered(teacher, lesson_begins, database):
    Shelf(database, ROUTINES, Routine).clear()
    teacher.assistant.load(teacher.assistant._own)
    assert lesson_begins() == []
