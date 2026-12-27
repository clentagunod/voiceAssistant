"""Matching quality with the real model. None of these sentences were used for tuning."""

import pytest

from voiceassist.core.matcher import Decision, Matcher
from voiceassist.core.text import wants_something_else

pytestmark = pytest.mark.models


@pytest.fixture
def matcher(embedder, commands):
    matcher = Matcher(embedder, 0.72, 0.60)
    matcher.set_commands(commands)
    return matcher


@pytest.mark.parametrize(
    ("heard", "action"),
    [
        ("Open our lesson today.", "file.open"),
        ("open our lessen today", "file.open"),
        ("start the listen", "file.open"),
        ("Next slide, please!", "presentation.next"),
        ("neck slide", "presentation.next"),
        ("next slides", "presentation.next"),
        ("nest slide", "presentation.next"),
        ("necks light please", "presentation.next"),
        ("could you go to the next slide", "presentation.next"),
        ("previous lied", "presentation.previous"),
        ("go to the previews slide", "presentation.previous"),
        ("first slight", "presentation.first"),
        ("last slides", "presentation.last"),
        ("close the presentations", "presentation.close"),
        ("end the slide show", "presentation.close"),
        ("stop listing", "assistant.stop"),
    ],
)
def test_right_command_is_found(matcher, heard, action):
    match = matcher.match(heard)
    assert match.command.action == action
    assert match.decision is not Decision.IGNORE


@pytest.mark.parametrize("heard", ["next slide please", "neck slide", "open our lesson today"])
def test_key_commands_run_without_asking(matcher, heard):
    assert matcher.match(heard).decision is Decision.RUN


@pytest.mark.parametrize(
    "heard", ["please close the door", "stop talking", "close the window", "next question please"]
)
def test_near_misses_never_run_without_asking(matcher, heard):
    assert matcher.match(heard).decision is not Decision.RUN


@pytest.mark.parametrize(
    ("heard", "never"),
    [
        ("open up the slides", "presentation.close"),
        ("start the slideshow", "presentation.close"),
        ("close the lesson", "file.open"),
        ("previous", "presentation.next"),
    ],
)
def test_opposites_are_never_offered(matcher, heard, never):
    command = matcher.match(heard).command
    assert command is None or command.action != never


@pytest.mark.parametrize(
    ("heard", "phrase", "has_number", "result"),
    [
        ("print file 2", "file 2", True, True),
        ("print file 2", "save file 2", True, True),
        ("remove reminder 2", "delete reminder 2", True, False),
        ("quit file 2", "close file 2", True, False),
        ("open file 2", "file 2", True, False),
        ("save the file", "close the file", False, True),
        ("stop the countdown", "cancel the timer", False, False),
        ("hide the score", "score", False, False),
    ],
)
def test_a_verb_with_another_meaning_counts(heard, phrase, has_number, result):
    assert wants_something_else(heard, phrase, has_number) is result


@pytest.mark.parametrize(
    "heard",
    [
        "chlorophyll is what makes leaves green",
        "next, we will talk about the water cycle",
        "who wants to answer number three",
        "open your notebooks and copy this",
        "the last group will report tomorrow",
        "can you see the board from the back",
        "the first thing a plant needs is light",
        "listen to your classmates",
        "our quiz is on friday",
        "very good, let us clap for her",
        "what do you think happens at night",
        "don't go to the next slide",
        "do not close the presentation",
        "",
        "...",
    ],
)
def test_classroom_talk_is_ignored(matcher, heard):
    match = matcher.match(heard)
    assert match.decision is Decision.IGNORE, (match.phrase, match.score)
