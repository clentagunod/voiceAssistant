"""Reminders, notes, the class, the score, routines, the daily briefing, and answers."""

from datetime import datetime, timedelta

import numpy as np
import pytest

from conftest import FakeDesktop, make_computer, word_vectors
from voiceassist.actions import machine
from voiceassist.actions.abilities import Abilities
from voiceassist.actions.briefing import briefing
from voiceassist.actions.classroom import CLASSES, ClassList, Classroom
from voiceassist.actions.display import Board
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.library import Library
from voiceassist.actions.notes import NOTES, Note
from voiceassist.actions.reminders import REMINDERS, Reminder, Reminders
from voiceassist.actions.routines import ROUTINES, Routine, Routines, waiting_time
from voiceassist.actions.runner import ActionRunner
from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.core.assistant import Outcome, State
from voiceassist.core.language import STILL_LOADING
from voiceassist.core.matcher import Matcher
from voiceassist.storage.shelf import Shelf

MONDAY = datetime(2026, 12, 28, 10, 0)


class Hands:
    """A wall clock that is moved by hand."""

    def __init__(self, now=MONDAY):
        self.now = now

    def __call__(self):
        return self.now

    def move(self, **by):
        self.now += timedelta(**by)


@pytest.fixture
def wall():
    return Hands()


@pytest.fixture
def reminders(database, wall):
    return Reminders(Shelf(database, REMINDERS, Reminder), wall)


@pytest.fixture
def shown():
    return []


@pytest.fixture
def do(database, shown):
    computer = make_computer(database, FakeDesktop(), show=shown.append)
    return lambda target, value=None: computer.run(target, value)


# --- Reminders --------------------------------------------------------------------------------


def test_a_reminder_comes_once_at_its_time(reminders, wall):
    said = reminders.do("add", "at 3 PM to submit the grades")
    assert said == "I'll remind you today at 3 PM: submit the grades."
    assert reminders.today() == ["at 3 PM, submit the grades"]
    assert reminders.due() == ""
    wall.move(hours=4, minutes=59, seconds=59)
    assert reminders.due() == ""
    wall.move(seconds=1)
    assert reminders.due() == "Reminder: submit the grades."
    assert reminders.due() == ""
    assert reminders.do("list", None) == "You have no reminders."


def test_every_weekday_skips_the_weekend(reminders, wall):
    reminders.do("add", "every weekday at 7 to check the attendance")
    fired = []
    for _ in range(7 * 24):
        wall.move(hours=1)
        if said := reminders.due():
            fired.append((f"{wall.now:%a %H:%M}", said))
    text = "Reminder: check the attendance."
    days = ("Tue", "Wed", "Thu", "Fri", "Mon")
    assert fired == [(f"{day} 07:00", text) for day in days]


def test_a_time_that_was_missed_is_told_later_but_not_repeated(database, reminders, wall):
    reminders.do("add", "in 20 minutes to turn off the oven")
    reminders.do("add", "every day at 11 to drink water")
    wall.move(days=1, hours=8)  # The computer was off.
    later = Reminders(Shelf(database, REMINDERS, Reminder), wall)
    assert later.due() == "This was for on Monday, December 28, at 10:20 AM: turn off the oven."
    assert later.due() == ""
    assert later.do("list", None) == "Your reminders. 2: every day at 11 AM, drink water."


def test_an_alarm_rings_until_it_is_stopped(reminders, wall):
    assert reminders.do("alarm", "for 10:30") == "The alarm rings today at 10:30 AM."
    wall.move(minutes=30)
    assert reminders.due() == "Alarm! It is 10:30 AM."
    assert reminders.is_ringing and reminders.due() == ""
    wall.move(seconds=15)
    assert reminders.due().startswith("Alarm!")
    assert reminders.stop_ringing() and not reminders.stop_ringing()
    wall.move(seconds=15)
    assert reminders.due() == ""


def test_an_alarm_gives_up_and_can_come_back(reminders, wall):
    reminders.do("alarm", "in 5 minutes")
    wall.move(minutes=5)
    assert reminders.due()
    assert reminders.do("again", 600) == "I'll remind you again today at 10:15 AM."
    assert not reminders.is_ringing
    wall.move(minutes=10)
    assert reminders.due() and reminders.is_ringing
    wall.move(minutes=5)
    assert reminders.due() == "" and not reminders.is_ringing


def test_reminders_that_make_no_sense(reminders, wall):
    with pytest.raises(ActionError, match="Say when as well"):
        reminders.do("add", "to call the parents")
    with pytest.raises(ActionError, match="There was no reminder yet"):
        reminders.do("again", None)
    with pytest.raises(ActionError, match="There is no reminder 4"):
        reminders.do("remove", 4)
    reminders.do("add", "tomorrow at 9 to call the parents")
    assert reminders.do("remove", 1) == "Reminder 1 is gone."
    wall.move(days=2)
    assert reminders.due() == ""


# --- Notes and to-do list ---------------------------------------------------------------------


def test_the_to_do_list(do):
    assert do("note list") == "There is nothing on your list."
    assert do("note add {text}", "buy chalk") == "Number 1: buy chalk."
    do("note add {text}", "Print the exam")
    do("note add {text}", "call Ben's parents")
    assert do("note done {number}", 2) == "Number 2 is done. 2 are left."
    assert do("note list") == "On your list. 1: Buy chalk. 3: Call Ben's parents."
    assert do("note done {text}", "buying chalk") == "Number 1 is done. One is left."
    assert do("note remove {number}", 3) == "Number 3 is gone."
    assert do("note tidy") == "I removed 2 finished ones."
    assert do("note add {text}", "sleep") == "Number 1: sleep."
    assert do("note add {text}", "By chalk") == "Number 2: buy chalk."  # as it is written down
    with pytest.raises(ActionError, match="There is no number 9 on your list"):
        do("note done {number}", 9)
    with pytest.raises(ActionError, match="There is no “dance” on your list"):
        do("note done {text}", "dance")


def test_a_long_list_is_not_read_to_the_end(do):
    for number in range(9):
        do("note add {text}", f"thing {number}")
    assert do("note list").endswith("7: Thing 6. And 2 more on the Organizer page.")


# --- The class --------------------------------------------------------------------------------


@pytest.fixture
def classes(database):
    shelf = Shelf(database, CLASSES, ClassList)
    shelf.add(ClassList("7B", ["Ada", "Ben", "Cleo", "Dan", "Eve"]))
    shelf.add(ClassList("Grade 8 Rizal", ["Finn", "Gina"]))
    return shelf


def test_nobody_is_picked_twice_until_everyone_had_a_turn(do, classes, shown):
    names = classes.get(1).students
    for _ in range(3):
        round_ = [do("class pick") for _ in names]
        assert sorted(said.split(".")[0] for said in round_) == names
        assert [said.endswith("That was everyone.") for said in round_] == [False] * 4 + [True]
    picked = [board.rows[0][0] for board in shown]
    assert all(a != b for a, b in zip(picked, picked[1:], strict=False))


def test_a_changed_class_keeps_working(do, classes):
    do("class pick")
    kept = classes.get(1)
    classes.put(1, ClassList("7B", ["Zoe"], kept.had_turn))
    assert do("class pick") == do("class pick") == "Zoe. That was everyone."
    assert do("class again") == "Everyone can be picked again."


def test_groups_are_fair(do, classes, shown):
    assert do("class groups {number}", 2) == "2 groups of 2 or 3."
    board = shown.pop()
    names = [name for _, group in board.rows for name in group.split(", ")]
    assert board.title == "Groups" and sorted(names) == classes.get(1).students
    assert do("class size {number}", 2) == "2 groups of 2 or 3."
    for count in (0, 6):
        with pytest.raises(ActionError, match=f"can't make {count} groups of 5 students"):
            do("class groups {number}", count)


def test_changing_the_class(do, classes, database):
    said = do("class use {text}", "grade eight Rizal")
    assert said == "This is Grade 8 Rizal now, with 2 students."
    assert do("class pick").split(".")[0] in ("Finn", "Gina")
    with pytest.raises(ActionError, match="There is no class called “the moon”"):
        do("class use {text}", "the moon")
    classes.remove(2)
    assert do("class pick").split(".")[0] in classes.get(1).students


def test_without_a_class(do, database):
    with pytest.raises(ActionError, match="There is no class list yet"):
        do("class pick")
    Shelf(database, CLASSES, ClassList).add(ClassList("empty", []))
    with pytest.raises(ActionError, match="There is no class list yet"):
        do("class groups {number}", 2)


def test_picking_is_random(database, shown):
    Shelf(database, CLASSES, ClassList).add(ClassList("all", [str(i) for i in range(50)]))
    first = {Classroom(database, shown.append).do("groups", 10) and shown[-1] for _ in range(3)}
    assert len(first) == 3


# --- The score --------------------------------------------------------------------------------


def test_the_scoreboard(do, shown):
    with pytest.raises(ActionError, match="There is no score yet"):
        do("score show")
    assert do("score 1 {text}", "team A") == "Team A has 1."
    assert shown[-1] == Board("Score", (("Team A", "1"),), seconds=8)
    with pytest.raises(NeedsYes, match="There is no “Team B” yet. Should I add it") as question:
        do("score 5 {text}", "team B")
    assert question.value.go_on() == "Team B has 5."
    assert do("score 2 {text}", "Team A.") == "Team A has 3."
    assert do("score -1 {text}", "the b team") == "Team B has 4."
    assert do("score show") == "Team A 3, Team B 4."
    assert shown[-1].seconds == 0
    do("score 1 {text}", "team A")
    assert shown[-1].rows[0] == ("Team A", "4") and shown[-1].seconds == 0  # It stays now.
    do("score hide")
    assert shown[-1] == Board()
    assert do("score reset") == "The score starts again."
    with pytest.raises(ActionError, match="There is no score yet"):
        do("score show")


def test_teams_with_long_names_may_be_misheard(do):
    do("score 1 {text}", "Dragons")
    assert do("score 1 {text}", "the dragon") == "Dragons has 2."
    with pytest.raises(NeedsYes):
        do("score 1 {text}", "Eagles")
    do("score reset")
    do("score 1 {text}", "team one")
    assert do("score 1 {text}", "Team 1") == "Team one has 2."
    do("score reset")
    assert do("score 1 {text}", "teammate") == "Team A has 1."  # as it is often written down


# --- Routines ---------------------------------------------------------------------------------


@pytest.fixture
def routines(database):
    shelf = Shelf(database, ROUTINES, Routine)
    steps = ["open file 1", "wait 2 seconds", "volume 60 percent", "set a timer for 5 minutes"]
    shelf.add(Routine("Start class", steps))
    return shelf


def test_a_routine_does_its_steps_in_order(routines):
    done = []

    def carry_out(step):
        done.append(step)
        return f"{step}!" if step != "volume 60 percent" else ""

    said = Routines(routines, carry_out, done.append).run(1)
    assert done == ["open file 1", 2, "volume 60 percent", "set a timer for 5 minutes"]
    assert said == "open file 1! set a timer for 5 minutes!"


def test_a_routine_stops_at_what_fails(routines):
    done = []

    def carry_out(step):
        done.append(step)
        raise ActionError("There is no file 1.")

    with pytest.raises(ActionError, match="Step 1 didn't work. There is no file 1."):
        Routines(routines, carry_out, done.append).run(1)
    assert done == ["open file 1"]
    with pytest.raises(ActionError, match="isn't there any more"):
        Routines(routines, carry_out).run(7)


def test_a_routine_cannot_start_itself(routines):
    routine = Routines(routines, lambda _: routine.run(1), lambda _: None)
    with pytest.raises(ActionError, match="A routine can't start another routine"):
        routine.run(1)


@pytest.mark.parametrize(
    ("step", "seconds"),
    [("wait 5 seconds", 5), ("Wait a minute.", 60), ("wait", 1), ("wait 2 hours", 60)],
)
def test_waiting(step, seconds):
    assert waiting_time(step) == seconds
    assert waiting_time("next slide") is None


# --- Your day ---------------------------------------------------------------------------------


def test_the_briefing(do, database, monkeypatch):
    Shelf(database, NOTES, Note).add(Note("Buy chalk"))
    Shelf(database, NOTES, Note).add(Note("Print the exam", is_done=True))
    monkeypatch.setattr(machine, "battery", lambda: "The battery is at 80 percent.")
    said = do("day briefing")
    assert f"Today is {datetime.now():%A, %B %-d}, and it is " in said
    assert said.endswith(
        "The battery is at 80 percent. No more reminders for today. "
        "You have 1 thing on your list: Buy chalk."
    )


def test_a_full_day():
    reminders = [f"at {hour} PM, class {hour}" for hour in range(1, 7)]
    said = briefing(datetime(2026, 12, 28, 7, 5), "", reminders, [])
    assert said == (
        "Good morning. Today is Monday, December 28, and it is 7:05 AM. You have 6 reminders for "
        "today: at 1 PM, class 1; at 2 PM, class 2; at 3 PM, class 3; at 4 PM, class 4, and 2 "
        "more. There is nothing on your list."
    )


# --- Together with the assistant --------------------------------------------------------------


@pytest.fixture
def assistant(make_assistant, database, menu):
    """Everything is real, apart from the screen, the microphone and the voice."""
    assistant = make_assistant(
        library=Library(database),
        others=Matcher(word_vectors, 0.72, 0.60),
        transcribe=lambda _: assistant.hears,
        may_be_called=lambda _, name: name.split_off(assistant.hears)[1],
    )
    runner = ActionRunner(database, desktop=FakeDesktop(), show=assistant.test.events.append)
    runner.abilities = Abilities(assistant._take_step, assistant._think, assistant._will_think)
    assistant.runner = runner
    runner._computer = make_computer(
        database, FakeDesktop(), show=assistant.test.events.append, abilities=runner.abilities
    )
    return assistant


def ask(assistant, text, **how):
    outcome = assistant.handle(text, addressed=True, **{"how": "typed", **how})
    return outcome.kind, outcome.message


@pytest.mark.parametrize(
    ("said", "action"),
    [
        ("Remind me at 3 PM to submit the grades.", "remind add {text}"),
        ("Please remind me every weekday at 7 to check the attendance", "remind add {text}"),
        ("Wake me up at 6:30.", "remind alarm {text}"),
        ("Set an alarm for 6 tomorrow", "remind alarm {text}"),
        ("Remind me again in 5 minutes", "remind again {duration}"),
        ("What are my reminders?", "remind list"),
        ("Delete reminder number 2", "remind remove {number}"),
        ("Note: buy chalk.", "note add {text}"),
        ("Add milk to my list", "note add {text}"),
        ("Had milk to my list", "note add {text}"),
        ("What's on my list?", "note list"),
        ("Number 2 is done.", "note done {number}"),
        ("Cross off buy chalk", "note done {text}"),
        ("Pick a student.", "class pick"),
        ("Make 5 groups", "class groups {number}"),
        ("Make groups of four", "class size {number}"),
        ("Switch to class 7B", "class use {text}"),
        ("Point for team A!", "score 1 {text}"),
        ("Two points for the blue team", "score 2 {text}"),
        ("Give team B 5 points", "score 5 {text}"),
        ("Minus one for team A", "score -1 {text}"),
        ("3 points for team B", "score 3 {text}"),
        ("Add 4 points for the Eagles", "score 4 {text}"),
        ("1 point to team B", "score 1 {text}"),
        ("Give team B5 points", "score 5 {text}"),
        ("Show the score", "score show"),
        ("Good morning!", "day briefing"),
        ("What is 15 percent of 240?", "answer {text}"),
        ("How many days until June 5?", "answer {text}"),
        ("Why is the sky blue?", "answer {text}"),
        # These must stay what they were.
        ("Set a timer for 5 minutes", None),
        ("Switch to Firefox", "switch {text}"),
        ("Stop the timer", None),
        ("Start dictation", "mode dictation"),
        ("What time is it?", None),
    ],
)
def test_what_people_say(assistant, said, action):
    match = assistant.match(said)
    assert match.decision.value == "run", match
    target = match.command.target if match.command.action == "computer.run" else None
    assert target == action


def test_points_are_never_guessed(assistant):
    for said in ("6 points for team A", "Seven points to team B", "Give team A 8 points"):
        assert assistant.match(said).decision.value != "run", said
    assert assistant.match("Give team B5 points").value == "team B"


def test_sums_are_answered_and_questions_need_the_ai(assistant):
    assert ask(assistant, "What is 15 percent of 240?") == ("done", "That is 36.")
    kind, message = ask(assistant, "Why is the sky blue?")
    assert kind == "failed" and message.startswith("I don't know that. Say “search Google for”")
    assert ask(assistant, "Blue sky")[0] == "unknown"


def test_a_question_that_comes_too_early_can_be_asked_again(assistant):
    class Loading:
        is_getting_ready = True
        __call__ = write = close = lambda *_: None

    assistant._language = Loading()
    for said in ("Why is the sky blue?", "Answer the question who was Rizal"):
        assert ask(assistant, said) == ("failed", STILL_LOADING), said
    assert ask(assistant, "What is 15 percent of 240?") == ("done", "That is 36.")


def test_a_question_in_a_lecture_is_not_answered(assistant, database):
    database.set("assistant.mode", "always")
    assistant.load(assistant._own)
    for text in ("What is 15 percent of 240?", "Why is the sky blue?"):
        assert assistant.handle(text) is None


def test_a_routine_uses_what_can_be_said(assistant, database, routines):
    assistant.load(assistant._own)
    kind, message = ask(assistant, "Start class")
    assert (kind, message) == ("failed", "Step 1 didn't work. There is no file 1.")
    routines.put(1, Routine("Start class", ["note buy chalk", "what is on my list"]))
    assistant.load(assistant._own)
    said = "Number 1: buy chalk. On your list. 1: Buy chalk."
    assert ask(assistant, "Ana, start class!") == ("done", said)


def test_a_routine_can_end_with_sleep(assistant, routines):
    routines.put(1, Routine("End class", ["note buy chalk", "stop listening"]))
    assistant.load(assistant._own)
    said = "Number 1: buy chalk. Okay, I'll stop listening."
    assert ask(assistant, "End class") == ("done", said)
    assert assistant._is_asleep and not assistant._stop.is_set()
    routines.put(1, Routine("End class", ["turn yourself off"]))
    assistant.load(assistant._own)
    assert ask(assistant, "End class") == ("done", "Goodbye.")
    assert assistant._stop.is_set()


@pytest.mark.parametrize(
    ("step", "problem"),
    [
        ("make me a sandwich", "I don't know the step “make me a sandwich”."),
        ("shut down the computer", "“shut down the computer” needs a yes, so it can't be a step."),
        ("start class", "A routine can't start another routine."),
        ("press enter", "I only do that for a saved voice"),
    ],
)
def test_what_cannot_be_a_step(assistant, routines, step, problem):
    routines.put(1, Routine("Start class", [step]))
    assistant.load(assistant._own)
    kind, message = ask(assistant, "Start class", how="voice")
    assert kind == "failed" and problem in message


def test_an_alarm_is_said_aloud_and_stop_is_enough(assistant, database):
    computer = assistant.runner._computer
    wall = Hands()
    computer.reminders = Reminders(Shelf(database, REMINDERS, Reminder), wall)
    computer.reminders.do("alarm", "in 5 minutes")
    assistant._speak = False  # An alarm without a sound would be useless.
    assert not assistant._remind()
    wall.move(minutes=5)
    assistant._fall_asleep()
    assert assistant._remind()
    assert assistant.test.speaker.said == ["Alarm! It is 10:05 AM."]
    assert Outcome("reminder", "Alarm! It is 10:05 AM.") in assistant.test.events
    assistant.hears = "Stop."
    assert assistant._hear(np.zeros(SAMPLE_RATE, np.float32))
    assert not assistant.runner.is_ringing and assistant._is_asleep
    wall.move(minutes=1)
    assert not assistant._remind()


def test_ten_more_minutes_is_for_the_alarm_the_timer_or_the_last_reminder(assistant, database):
    computer = assistant.runner._computer
    wall = Hands()
    computer.reminders = Reminders(Shelf(database, REMINDERS, Reminder), wall)
    assert ask(assistant, "Ten more minutes") == ("failed", "No timer is running.")
    computer.reminders.do("alarm", "in 5 minutes")
    wall.move(minutes=5)
    assert assistant._remind() and assistant.runner.is_ringing
    ask(assistant, "Set a timer for 5 minutes")
    again = ("done", "I'll remind you again today at 10:15 AM.")
    assert ask(assistant, "Ten more minutes") == again and not assistant.runner.is_ringing
    assert ask(assistant, "Ten more minutes") == ("done", "15 minutes left.")
    ask(assistant, "Cancel the timer")
    assert ask(assistant, "Ten more minutes") == again


def test_going_to_sleep_silences_an_alarm(assistant, database):
    computer = assistant.runner._computer
    wall = Hands()
    computer.reminders = Reminders(Shelf(database, REMINDERS, Reminder), wall)
    computer.reminders.do("alarm", "in 5 minutes")
    wall.move(minutes=5)
    assistant._remind()
    assistant._fall_asleep()
    assert not assistant.runner.is_ringing
    assistant._show_listening(type("Quiet", (), {"is_speaking": False}))
    assert assistant._state is State.ASLEEP
