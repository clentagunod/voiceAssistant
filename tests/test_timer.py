"""The timer for the class: steps in a row, the warning before the end, and the countdown."""

import time

import pytest

from conftest import FakeDesktop, FakeImpress, word_vectors
from voiceassist.actions.display import Countdown, as_text, clock_face
from voiceassist.actions.errors import ActionError
from voiceassist.actions.library import Library
from voiceassist.actions.runner import ActionRunner
from voiceassist.actions.timer import ClassTimer, Timer, steps_in
from voiceassist.core.assistant import Outcome
from voiceassist.core.matcher import Matcher
from voiceassist.core.rights import SLIDES
from voiceassist.storage.database import SavedVoice


class Lesson:
    """A timer whose time only passes when a test says so."""

    def __init__(self, warn_before=60):
        self.now, self.shown = 100.0, []
        clock = Timer(lambda: self.now)
        self.timer = ClassTimer(self.shown.append, lambda: warn_before, clock)

    def do(self, what, said=None):
        return self.timer.do(what, said)

    def wait(self, seconds):
        """Everything it says until then, by the second at which it says it."""
        said = {}
        for passed in range(1, seconds + 1):
            self.now += 1
            if text := self.timer.warning() or self.timer.news():
                said[passed] = text
        return said


@pytest.fixture
def lesson():
    return Lesson()


# --- Several steps in one sentence ----------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "steps"),
    [
        ("5 minutes group work, then 3 minutes sharing", "300 group work, 180 sharing"),
        ("Five minutes group work then three minutes sharing.", "300 group work, 180 sharing"),
        ("5-minute group work and then a 3-minute discussion", "300 group work, 180 discussion"),
        ("set a timer for 10 minutes of reading, then 5 minutes for me", "600 reading, 300 me"),
        ("set a timer for 5 minutes, then 3 minutes", "300, 180"),
        ("Think for one minute, share for 3 minutes", "60 Think, 180 share"),
        ("first we read for ten minutes, after that write for 30 minutes", "600 read, 1800 write"),
        ("1 minute and 30 seconds DNA quiz, 2 minutes break", "90 DNA quiz, 120 break"),
        ("they have five minutes to write followed by one minute to check", "300 write, 60 check"),
    ],
)  # fmt: skip
def test_steps_are_understood(said, steps):
    assert ", ".join(f"{step.seconds} {step.name}".strip() for step in steps_in(said)) == steps


@pytest.mark.parametrize(
    "said",
    [
        "set a timer for 5 minutes",
        "set a timer for 5 minutes and 30 seconds",
        "remind me in 5 minutes to drink and in 10 minutes to call",
        "what is 5 minutes plus 3 minutes",
        "how long are 2 minutes and 5 seconds and 3 hours",
        "skip ahead 30 seconds, then 2 minutes",
        "group work, then sharing",
        "we talked for five minutes about the test of last week and then for two minutes about me",
        "",
    ],
)
def test_other_sentences_are_no_steps(said):
    assert steps_in(said) == []


def test_steps_that_are_not_clear_are_explained(lesson):
    with pytest.raises(ActionError, match="5 minutes group work, then 3 minutes sharing"):
        lesson.do("steps", "reading and writing")
    assert not lesson.timer.is_running


# --- Time passes ----------------------------------------------------------------------------


def test_one_step_follows_the_other(lesson):
    said = lesson.do("steps", "5 minutes group work, then 3 minutes sharing, then 1 minute break")
    assert said == "5 minutes group work, then 3 minutes sharing, then 1 minute break."
    assert lesson.wait(601) == {
        240: "1 minute left.",
        300: "Time is up! Next: 3 minutes sharing.",
        420: "1 minute left.",
        480: "Time is up! Next: 1 minute break.",
        540: "Time is up!",  # too short for a warning
    }
    assert not lesson.timer.is_running
    assert [(c.name, c.then) for c in lesson.shown] == [
        ("group work", "3 minutes sharing"),
        ("sharing", "1 minute break"),
        ("break", ""),
    ]


@pytest.mark.parametrize(
    ("before", "minutes", "said"),
    [
        (60, 5, {240: "1 minute left.", 300: "Time is up!"}),
        (120, 5, {180: "2 minutes left.", 300: "Time is up!"}),
        (60, 1, {60: "Time is up!"}),
        (0, 5, {300: "Time is up!"}),
    ],
)
def test_it_warns_before_the_end(before, minutes, said):
    lesson = Lesson(before)
    lesson.timer.start(60 * minutes)
    assert lesson.wait(400) == said


def test_a_late_warning_says_what_is_really_left(lesson):
    lesson.timer.start(300)
    lesson.now += 243  # It was speaking until now.
    assert lesson.timer.warning() == "1 minute left."
    lesson.timer.start(300)
    lesson.now += 260
    assert lesson.timer.warning() == "40 seconds left."


def test_more_time(lesson):
    with pytest.raises(ActionError, match="No timer is running"):
        lesson.do("add", 60)
    lesson.timer.start(120)
    assert lesson.wait(70) == {60: "1 minute left."}
    assert lesson.do("add", 180) == "3 minutes and 50 seconds left."
    assert lesson.wait(300) == {170: "1 minute left.", 230: "Time is up!"}
    lesson.timer.start(120)
    lesson.wait(80)
    assert lesson.do("add", 10) == "50 seconds left."
    assert lesson.wait(10) == {}  # It has just said so.


def test_the_next_step_can_come_earlier(lesson):
    lesson.do("steps", "5 minutes reading, then 3 minutes writing")
    lesson.wait(10)
    assert lesson.do("skip") == "3 minutes writing."
    assert lesson.timer.tell() == "3 minutes left."
    with pytest.raises(ActionError, match="no next step"):
        lesson.do("skip")


# --- On the screen --------------------------------------------------------------------------


def test_it_is_only_shown_when_asked(lesson):
    lesson.timer.start(300)
    assert lesson.shown == []
    assert lesson.do("show") == ""
    assert lesson.shown == [Countdown(400.0, warn_before=60)]
    lesson.do("small")
    assert lesson.shown[-1].is_small
    lesson.do("add", 60)
    assert lesson.shown[-1] == Countdown(460.0, warn_before=60, is_small=True)
    lesson.do("hide")
    assert lesson.shown.pop() == Countdown()
    lesson.do("add", 60)
    assert len(lesson.shown) == 3  # It stays hidden.
    assert lesson.do("show", 600) == "The timer is set for 10 minutes."
    assert lesson.shown[-1] == Countdown(700.0, warn_before=60)
    assert lesson.timer.cancel() == "The timer is off."
    assert lesson.shown[-1] == Countdown()


def test_nothing_is_shown_without_a_timer(lesson):
    for what in ("show", "small"):
        with pytest.raises(ActionError, match="No timer is running"):
            lesson.do(what)
    lesson.timer.start(60)
    assert lesson.shown == []  # The wish to see it is over.


def test_a_clock_that_runs_backwards():
    times = {300: "5:00", 65: "1:05", 59.2: "1:00", 0.1: "0:01", 0: "0:00", -5: "0:00"}
    assert {seconds: clock_face(seconds) for seconds in times} == times
    assert clock_face(3605) == "1:00:05"
    assert as_text(Countdown(time.monotonic() + 59.9, "sharing")) == "1:00 sharing"
    assert as_text(Countdown()) == ""


# --- Whole sentences ------------------------------------------------------------------------


@pytest.fixture
def assistant(make_assistant, database, menu):
    assistant = make_assistant(library=Library(database), others=Matcher(word_vectors, 0.72, 0.60))
    show = assistant.test.events.append
    assistant.runner = ActionRunner(database, FakeImpress(), desktop=FakeDesktop(), show=show)
    return assistant


def countdowns(assistant):
    return [event for event in assistant.test.events if isinstance(event, Countdown)]


@pytest.mark.parametrize("lead", ["", "set a timer for "])
def test_steps_can_be_said_as_they_are(assistant, lead):
    said = f"Ana, {lead}5 minutes group work, then 3 minutes sharing."
    assert assistant.handle(said).message == "5 minutes group work, then 3 minutes sharing."
    (shown,) = countdowns(assistant)
    assert shown.ends == pytest.approx(time.monotonic() + 300, abs=1)
    assert (shown.name, shown.then) == ("group work", "3 minutes sharing")


def test_steps_need_the_name(assistant):
    said = "Five minutes group work, then three minutes sharing."
    assert assistant.handle(said, voice="Clent") is None
    assert not assistant.runner.is_timer_running


def test_what_can_be_said_about_a_timer(assistant):
    def say(text):
        return assistant.handle(f"Ana, {text}").message

    assert say("show the timer") == "No timer is running."
    assert say("set a timer for 5 minutes") == "The timer is set for 5 minutes."
    assert countdowns(assistant) == []
    assert say("show the timer") == ""
    assert say("give them two more minutes") == "7 minutes left."
    assert say("another minute") == "8 minutes left."
    assert say("make the timer small") == ""
    assert [c.is_small for c in countdowns(assistant)] == [False, False, False, True]
    assert say("hide the timer") == ""
    assert countdowns(assistant)[-1] == Countdown()
    assert say("stop the timer") == "The timer is off."
    assert say("set a timer with steps").startswith("Which steps?")
    assert say("5 minutes reading, then 3 minutes writing").startswith("5 minutes reading")


def test_a_student_who_helps_may_use_it(assistant, database):
    database.save_voice(SavedVoice("Jonah", b"", "", rights=SLIDES))
    assistant.load([])
    assert assistant.handle("Ana, show a timer for 5 minutes", voice="Jonah").kind == "done"
    assert assistant.handle("Ana, add 2 minutes", voice="Jonah").kind == "done"


def test_a_warning_is_spoken_but_nothing_keeps_it(make_assistant, database):
    database.set("voice.enabled", False)
    assistant = make_assistant()
    warnings = ["1 minute left."]
    assistant.runner.warning = lambda: warnings.pop() if warnings else ""
    assert assistant._remind()
    assert not assistant._remind()
    assert assistant.test.speaker.said == ["1 minute left."]
    outcomes = [event for event in assistant.test.events if isinstance(event, Outcome)]
    assert outcomes == [Outcome("done", "1 minute left.")]  # A "reminder" stays next to the clock.
