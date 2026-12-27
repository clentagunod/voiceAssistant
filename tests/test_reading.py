"""Reading aloud: what is read, in which parts, and that "stop" always works."""

import json
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import FakeDesktop, make_computer, window, word_vectors
from voiceassist.actions import reader
from voiceassist.actions.abilities import Abilities
from voiceassist.actions.errors import ActionError
from voiceassist.actions.reader import Reader, TextFinder, parts_of, unwrap
from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.core.assistant import Heard, ModeChanged, Outcome
from voiceassist.core.matcher import Matcher
from voiceassist.system import wait_for

# --- The parts --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("Hello. How are you? Fine!", ["Hello.", "How are you?", "Fine!"]),
        ("A title\nThe first line.", ["A title.", "The first line."]),
        ("Dr. Reyes met J. Rizal. They talked.", ["Dr. Reyes met J. Rizal.", "They talked."]),
        ("It costs 3.50 pesos, e.g. at noon.", ["It costs 3.50 pesos, e.g. at noon."]),
        ("Plants[note 1] grow.[2][3] They do.", ["Plants grow.", "They do."]),
        ("See https://example.org/a?b=1. Good.", ["See a link.", "Good."]),
        ("• **One**\n• Two\n---\n\n  \n", ["One.", "Two."]),
        ("He said “stop.” Then he left.", ["He said “stop.", "Then he left."]),
        ("", []),
        ("…\n***", []),
    ],
)
def test_text_is_read_in_sentences(text, parts):
    assert parts_of(text) == parts


def test_long_sentences_are_cut_where_a_person_breathes():
    clause = "the leaves catch the light of the sun"
    parts = parts_of(", ".join([clause] * 6) + ".")
    assert all(len(part) <= 110 for part in parts)
    assert parts[0] == f"{clause}, {clause},"
    assert " ".join(parts) == ", ".join([clause] * 6) + "."
    assert max(map(len, parts_of("word " * 100))) <= 110
    assert max(map(len, parts_of("x" * 500))) <= 111


def test_lines_of_a_pdf_are_put_together():
    text = "Good morning class. Today we talk\nabout how plants make their food\nfrom light."
    whole = "Good morning class. Today we talk about how plants make their food from light."
    assert unwrap(f"{text}\nSummary\n") == f"{whole}\nSummary"


# --- Reading ----------------------------------------------------------------------------------


class Voice:
    """Speaks without a sound. Each part takes until `finish`, unless it is hushed."""

    def __init__(self):
        self.said, self.may_finish, self.pauses = [], threading.Event(), []
        self.someone = []  # whether somebody speaks, each time it is asked

    def speak(self, text):
        if text:
            self.said.append(text)
            self.may_finish.wait(5)

    def abilities(self):
        return Abilities(
            speak=self.speak,
            hush=self.may_finish.set,
            hears_someone=lambda: bool(self.someone) and self.someone.pop(0),
        )


@pytest.fixture
def voice():
    return Voice()


@pytest.fixture
def make_reader(voice):
    return lambda: Reader(voice.abilities(), sleep=voice.pauses.append)


def test_it_reads_everything_and_is_over(make_reader, voice):
    voice.may_finish.set()
    read = make_reader().begin("One. Two.\nThree")
    assert wait_for(lambda: read.is_over, 5)
    assert voice.said == ["One.", "Two.", "Three."]
    assert voice.pauses == [0.9, 0.9, 0.9]


def test_it_waits_while_somebody_speaks_in_the_pause(make_reader, voice):
    voice.may_finish.set()
    voice.someone = [True, True, False]
    read = make_reader().begin("One. Two.")
    assert wait_for(lambda: read.is_over, 5)
    assert voice.pauses == [0.9, 0.2, 0.2, 0.9]


def test_stop_ends_it_at_once_and_it_can_go_on(make_reader, voice):
    read = make_reader().begin("One is first. Two is next. Three.")
    assert wait_for(lambda: voice.said, 5) == ["One is first."]
    assert read.take("one is first") == ""  # That was its own voice.
    assert read.take("One is... Stop!") == "I stopped reading. “Keep reading” goes on."
    assert read.is_over and voice.said == ["One is first."]
    read.go_on()  # It repeats what was cut off.
    assert wait_for(lambda: read.is_over, 5)
    assert voice.said[1:] == ["One is first.", "Two is next.", "Three."]
    with pytest.raises(ActionError, match="nothing left to read"):
        read.go_on()


def test_a_text_about_stopping_does_not_stop_it(make_reader, voice):
    read = make_reader().begin("Stop at the red light. Then go.")
    assert wait_for(lambda: voice.said, 5)
    assert read.take("Stop at the red light.") == "" and not read.is_over
    assert read.take("Stop at the red light. Enough!") and read.is_over


def test_nothing_to_read_or_no_voice(make_reader, voice):
    with pytest.raises(ActionError, match="I don't see any text there"):
        make_reader().begin(" \n ")

    def fail(_):
        raise ActionError("I don't have a voice right now.")

    voice.speak = fail
    with pytest.raises(ActionError, match="don't have a voice"):
        make_reader().begin("Hello.")


def test_a_lost_headset_ends_it(make_reader, voice, caplog):
    def fail(text):
        if text:
            raise RuntimeError("no such device")

    voice.speak = fail
    read = make_reader().begin("Hello.")
    assert wait_for(lambda: read.is_over, 5)
    assert "Could not read aloud" in caplog.text


# --- What is read -----------------------------------------------------------------------------


@pytest.fixture
def helpers(monkeypatch):
    """Stands in for the programs that look at the screen."""
    page = json.dumps(["A title", "A line that goes on\nin the next one."])
    found = {"selection.py": "The chosen words.", "accessibility.py": page}
    monkeypatch.setattr(
        reader, "run_tool", lambda *c, **_: next(v for k, v in found.items() if k in " ".join(c))
    )
    return found


def make_finder(kind="firefox", selects=True, may_look=True):
    desktop = FakeDesktop(window(kind))
    desktop.has_selection = lambda _: selects
    return TextFinder(desktop, lambda: "The slide.", lambda: may_look)


def test_where_the_text_comes_from(helpers):
    assert make_finder().selected() == "The chosen words."
    assert make_finder(selects=False).selected() == ""  # selected long ago, in another window
    assert make_finder().page() == "A title\nA line that goes on in the next one."
    assert make_finder("libreoffice-impress", may_look=False).page() == "The slide."
    with pytest.raises(ActionError, match="Select the text with the mouse"):
        make_finder(may_look=False).page()
    helpers["accessibility.py"] = None
    assert make_finder().page() == ""


# --- Together with the assistant --------------------------------------------------------------


@pytest.fixture
def assistant(make_assistant, helpers, library, database):
    """Reads with a voice that never finishes, so that a test decides when it stops."""
    database.set("assistant.mode", "always")
    said = SimpleNamespace(text="")
    others = Matcher(word_vectors, 0.85, 0.72)
    assistant = make_assistant(
        library=library,
        others=others,
        transcribe=lambda _: said.text,
        may_be_called=lambda *_: False,
    )
    voice = Voice()
    parts = assistant.test

    def say(text, *_):
        if threading.current_thread().name == "reading":  # and not one of its replies
            voice.speak(text)

    parts.speaker.say = say
    parts.speaker.hush = voice.may_finish.set
    desktop = FakeDesktop(window("firefox"))
    desktop.has_selection = lambda _: True
    computer = make_computer(database, desktop, abilities=parts.runner.abilities)
    parts.runner.run = lambda command, value=None: computer.run(command.target, value)
    parts.runner.end_mode = computer.end_mode
    type(parts.runner).mode = property(lambda _: computer.mode)
    parts.voice = voice

    def hear(text):
        said.text = text
        parts.events.clear()
        assistant._hear(np.zeros(SAMPLE_RATE, np.float32))
        return parts.events

    parts.hear = hear
    yield assistant
    computer.end_mode()
    del type(parts.runner).mode


def test_only_stop_can_be_said_while_it_reads(assistant):
    parts = assistant.test
    assistant.handle("read this", addressed=True)
    assert ModeChanged(Reader.explanation) in parts.events
    assert wait_for(lambda: parts.voice.said, 5) == ["The chosen words."]
    assert parts.hear("The chosen words. Next slide.") == []  # Text must never do anything.
    events = parts.hear("Stop.")
    assert events == [Outcome("done", "I stopped reading. “Keep reading” goes on.")]
    quiet = SimpleNamespace(is_speaking=False)
    assert assistant._leave_idle_mode(quiet) and parts.events[-1] == ModeChanged("")
    assert any(isinstance(event, Heard) for event in parts.hear("Good day."))


def test_what_it_reads_is_not_saved(assistant, database):
    parts = assistant.test
    assistant.handle("read this", addressed=True)
    assert wait_for(lambda: parts.voice.said, 5) == ["The chosen words."]
    parts.hear("The chosen words.")  # The microphone hears it too.
    parts.hear("Stop.")
    history = database.history()
    assert history and "chosen" not in repr(history).lower()


def test_talk_and_sleep_end_it(assistant):
    parts = assistant.test
    for end in (assistant.press_talk, assistant.sleep):
        parts.voice.may_finish.clear()
        parts.voice.said.clear()
        assistant.handle("read this", addressed=True)
        assert wait_for(lambda: parts.voice.said, 5) == ["The chosen words."]
        assert isinstance(parts.runner.mode, Reader)
        parts.events.clear()
        end()
        assistant._run_requests()
        assert parts.runner.mode is None and ModeChanged("") in parts.events, end
