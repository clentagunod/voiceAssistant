"""Lesson notes: what the teacher says is written down, commands keep working, nobody else is."""

import re
import threading
import zipfile
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import FakeDesktop, make_computer, word_vectors
from voiceassist.actions import lesson_notes
from voiceassist.actions.errors import ActionError
from voiceassist.actions.lesson_notes import LessonNotes
from voiceassist.actions.library import Library
from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.core.assistant import ModeChanged, Outcome
from voiceassist.core.matcher import Matcher
from voiceassist.core.recognition import Recognized
from voiceassist.storage.database import SavedVoice
from voiceassist.system import wait_for

LONG = "Plants make their own food from light, water and air. " * 8


@pytest.fixture
def documents(tmp_path, monkeypatch):
    folder = tmp_path / "Documents"
    folder.mkdir()
    monkeypatch.setattr(lesson_notes, "known_folder", lambda _: folder)
    return folder / "Lesson notes"


@pytest.fixture
def wall():
    return SimpleNamespace(now=datetime(2026, 12, 28, 10, 15))


@pytest.fixture
def make(documents, wall):
    def make(think=lambda *_: "", knows_voices=True):
        return LessonNotes(think, lambda: knows_voices, lambda: wall.now)

    return make


def text_of(document):
    with zipfile.ZipFile(document) as archive:
        assert archive.namelist()[0] == "mimetype"
        content = archive.read("content.xml").decode()
    return [line for line in re.sub(r"<[^>]+>", "", content).split("\n") if line.strip()]


def test_every_sentence_is_saved_at_once(make, documents, wall):
    notes = make().begin()
    notes.take("Good morning, class.")
    notes.take("Today: light & plants <3.")
    (document,) = documents.glob("*.odt")
    assert document.name == "Lesson 2026-12-28 10-15.odt"
    assert text_of(document) == [
        "Lesson of Monday, December 28, 2026",
        "10:15 AM to 10:15 AM, 8 words",
        "10:15 AM  Good morning, class. Today: light &amp; plants &lt;3.",
    ]
    wall.now += timedelta(minutes=5)
    notes.take("Now the homework.")
    assert text_of(document)[-1] == "10:20 AM  Now the homework."  # after a pause, a new paragraph
    assert [path.name for path in documents.iterdir()] == [document.name]  # nothing half-finished


def test_the_last_sentence_can_be_taken_back(make, documents):
    notes = make().begin()
    with pytest.raises(ActionError, match="There are no notes yet"):
        notes.do("undo")
    notes.take("Page 45.")
    notes.take("Ben, sit down!")
    notes.do("undo")
    assert notes.do("say") == "Page 45."
    assert "Ben" not in "".join(text_of(next(documents.glob("*.odt"))))
    with pytest.raises(ActionError, match="doesn't work right now"):
        notes.do("newline")


def test_two_lessons_in_one_minute_keep_their_own_documents(make, documents):
    for sentence in ("First.", "Second."):
        notes = make().begin()
        notes.take(sentence)
        assert notes.end().startswith("I wrote down 1 words")
    names = sorted(path.name for path in documents.iterdir())
    assert names == ["Lesson 2026-12-28 10-15 (2).odt", "Lesson 2026-12-28 10-15.odt"]


def test_nothing_said_leaves_nothing_behind(make, documents):
    notes = make().begin()
    assert notes.end() == "You didn't say anything, so there are no notes."
    notes.begin().take("Oops.")
    notes.do("undo")
    notes.end()
    assert list(documents.glob("*")) == []


def test_the_summary_comes_later(make, documents):
    may_finish, asked = threading.Event(), []

    def think(task, text, _tokens):
        asked.append(text)
        may_finish.wait(5)
        return "The lesson was about plants.\nThe homework is on page 45."

    notes = make(think).begin()
    notes.take(LONG)
    assert notes.end() == "I wrote down 80 words. Say “open my lesson notes” to see them."
    assert notes.errand.is_busy and notes.errand.news() == ""
    with pytest.raises(ActionError, match="still writing the summary"):
        notes.begin()
    may_finish.set()
    assert wait_for(notes.errand.news, 5) == "The summary of your lesson is ready."
    assert not notes.errand.is_busy and notes.errand.news() == ""
    text = text_of(next(documents.glob("*.odt")))
    assert text[2:5] == [
        "Summary by the AI model, which can be wrong",
        "The lesson was about plants.",
        "The homework is on page 45.",
    ]
    assert text[5] == "What was said" and text[6].startswith("10:15 AM  Plants make")
    assert asked == [LONG]


def test_a_very_long_lesson_is_summed_up_in_parts(make, documents):
    lengths = []
    notes = make(lambda _task, text, _tokens: lengths.append(len(text)) or "A part.").begin()
    for _ in range(90):
        notes.take(LONG)
    notes.end()
    assert wait_for(notes.errand.news, 5)
    assert len(lengths) == 2 and max(lengths) <= 24_000


def test_without_the_ai_model_there_is_no_summary(make, documents):
    notes = make().begin()
    notes.take(LONG)
    notes.end()
    assert "have no summary, because the AI model isn't on" in wait_for(notes.errand.news, 5)
    assert len(text_of(next(documents.glob("*.odt")))) == 3


def test_opening_the_newest_notes(make, documents, monkeypatch):
    opened = []
    monkeypatch.setattr(lesson_notes, "desktop_open", opened.append)
    notes = make()
    with pytest.raises(ActionError, match="There are no lesson notes yet"):
        notes.open_last()
    notes.begin().take("Hello.")
    notes.open_last()
    assert opened == [str(documents / "Lesson 2026-12-28 10-15.odt")]


def test_a_full_disk_is_explained(make, monkeypatch):
    def fail(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr(lesson_notes, "write_document", fail)
    with pytest.raises(ActionError, match="couldn't save the lesson notes. Is the disk full"):
        make().begin().take("Hello.")


# --- Together with the assistant --------------------------------------------------------------


@pytest.fixture
def teacher(make_assistant, database, menu, documents, monkeypatch):
    """Listens to saved voices only. `say` gives it a sentence, and tells what it did."""
    database.save_voice(SavedVoice("Clent", "test", b"", True))
    database.set("recognition.mode", "voice")
    said = SimpleNamespace(text="", by="Clent")
    model = SimpleNamespace(offer=print, asleep=False, is_getting_ready=False)
    model.rest = lambda: setattr(model, "asleep", True)
    model.write = lambda *_: "About plants."

    def recognize(_audio, _short):
        return Recognized(said.by, accepted=bool(said.by), is_sure=True)

    recognize.reload = lambda: None
    assistant = make_assistant(
        library=Library(database),
        others=Matcher(word_vectors, 0.72, 0.60),
        transcribe=lambda _: said.text,
        may_be_called=lambda *_: False,
        recognize=recognize,
        language=model,
    )
    parts = assistant.test
    computer = make_computer(database, FakeDesktop(), abilities=parts.runner.abilities)
    runner = parts.runner

    def run(command, value=None):
        if command.action == "computer.run":
            return computer.run(command.target, value)
        runner.ran.append(command.action)
        return ""

    runner.run = run
    runner.end_mode = computer.end_mode
    runner.reminder = computer.lesson.errand.news
    monkeypatch.setattr(type(runner), "mode", property(lambda _: computer.mode), raising=False)
    is_writing = property(lambda _: computer.lesson.errand.is_busy)
    monkeypatch.setattr(type(runner), "is_writing", is_writing)

    def say(text, by="Clent"):
        said.text, said.by = text, by
        parts.events.clear()
        assistant._hear(np.zeros(SAMPLE_RATE, np.float32))
        return parts.events

    return SimpleNamespace(say=say, assistant=assistant, runner=runner, model=model, **vars(said))


def notes_in(documents):
    return text_of(next(documents.glob("*.odt")))[-1]


def test_a_lesson_from_start_to_end(teacher, documents, database):
    events = teacher.say("Ana, take notes.")
    assert Outcome("done", "I'm taking notes.") == next(
        Outcome(e.kind, e.message) for e in events if isinstance(e, Outcome)
    )
    assert any(isinstance(event, ModeChanged) and event.explanation for event in events)
    teacher.say("Today we talk about plants.")
    teacher.say("Can I go to the toilet?", by="")  # a student
    teacher.say("Next slide.")
    teacher.say("They need water and light.")
    assert teacher.runner.ran == ["presentation.next"]
    assert notes_in(documents).endswith("Today we talk about plants. They need water and light.")
    assert teacher.assistant.test.speaker.said == ["I'm taking notes.", "Next slide."]
    events = teacher.say("Stop taking notes.")
    assert ModeChanged("") in events
    teacher.say("Goodbye everybody.")
    assert "Goodbye" not in notes_in(documents)
    # The log says when notes were taken, but not a word of them.
    log = " ".join(entry.heard for entry in database.history())
    assert "take notes" in log and "plants" not in log and "water" not in log


def test_the_ai_model_stays_awake_until_the_summary_is_done(teacher, documents):
    may_finish = threading.Event()
    teacher.model.write = lambda *_: may_finish.wait(5) and "About plants."
    teacher.say("Ana, take notes.")
    teacher.say(LONG)
    teacher.assistant._fall_asleep()
    assert teacher.assistant._is_asleep and not teacher.model.asleep
    may_finish.set()
    assert wait_for(teacher.assistant._remind, 5)
    assert teacher.model.asleep
    assert teacher.assistant.test.speaker.said[-1] == "The summary of your lesson is ready."


def test_notes_are_only_for_saved_voices(teacher, database):
    database.set("recognition.mode", "general")
    teacher.assistant.load(teacher.assistant._own)
    events = teacher.say("Ana, take notes.")
    messages = [event.message for event in events if isinstance(event, Outcome)]
    assert messages[0].startswith("I only write down saved voices, so that no student is recorded")
