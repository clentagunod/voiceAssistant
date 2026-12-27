"""The steps of a routine are checked before they are saved."""

import time

import pytest

from voiceassist.actions.library import Library
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.actions.steps import Steps
from voiceassist.core.commands import Command, starter_commands
from voiceassist.storage.shelf import Shelf


@pytest.fixture
def steps(database, library):
    Shelf(database, ROUTINES, Routine).add(Routine("Start class", ["open file 1"]))
    library.reload()
    greeting = Command(["greet the class"], "assistant.say", reply="Good morning!")
    return Steps(library, [*starter_commands(), greeting])


@pytest.mark.parametrize(
    "step",
    ["open file 1", "Open file number one.", "volume 60 percent", "set the volume to 60 percent"]
    + ["set a timer for 5 minutes", "greet the class", "wait 5 seconds", "Next slide"]
    + ["search google for the water cycle", "note: buy chalk", "good morning"],
)
def test_what_can_be_a_step(steps, step):
    assert steps.problem(step) == ""


@pytest.mark.parametrize(
    ("step", "problem"),
    [
        ("opn file 1", "I don't know “opn file 1”. Did you mean “open file 1”?"),
        ("make me a coffee and sing", "I don't know “make me a coffee and sing”."),
        ("open file", "“open file” is not complete. Which number?"),
        ("search google", "“search google” is not complete. What should I search for?"),
        ("shut down the computer", "can't be a step. I always ask before I do that."),
        ("open calculator", "can't be a step. Allow the app on the Apps page first."),
        ("start class", "can't be a step. A routine can't start another routine."),
    ],
)
def test_what_cannot_be_a_step(steps, step, problem):
    assert steps.problem(step).endswith(problem)


def test_an_allowed_app_can_be_a_step(steps, library):
    library.switch(library.find("app.open", "calculator"), True)
    assert steps.problem("open calculator") == ""


def test_every_offered_step_works(steps, library):
    offered = steps.choices()
    assert len(offered) > 900
    assert not any(item.asks_first or item.is_app for item in offered)
    assert "Start class" not in {item.title for item in offered}
    for item in offered[::40]:
        assert steps.problem(item.say[0].replace("…", "something nice")) == "", item.title


def test_a_name_that_means_something_else_already(steps):
    assert steps.is_taken("next slide") and steps.is_taken("Greet the class")
    assert steps.is_taken("Good morning")
    assert not steps.is_taken("start class")  # That is the routine itself.
    assert not steps.is_taken("end class")


def test_steps_are_checked_quickly(database):
    began = time.monotonic()
    Steps(Library(database), []).problem("open file 1")
    assert time.monotonic() - began < 3
