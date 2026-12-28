"""Live captions: only what the teacher says to the class is shown, and none of it is saved."""

from types import SimpleNamespace

import numpy as np
import pytest

from conftest import FakeMicrophone
from voiceassist.actions.display import Caption, NoiseMeter, as_text
from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.core.assistant import ModeChanged, Outcome

AUDIO = np.zeros(SAMPLE_RATE, np.float32)


@pytest.fixture
def teacher(teacher):
    """`say` and `begin` only return the captions that were made of a sentence."""
    say, said = teacher.say, teacher.said

    def begin(text, by="Clent", is_sure=True):
        """The first words, while the sentence goes on."""
        said.text, said.by, said.is_sure = text, by, is_sure
        teacher.events.clear()
        teacher.assistant._until_preview = 0
        splitter = SimpleNamespace(is_speaking=True, so_far=lambda: AUDIO)
        teacher.assistant._preview(FakeMicrophone(), splitter, AUDIO.size)
        return captions(teacher.events)

    def captions(events):
        return [event for event in events if isinstance(event, Caption)]

    teacher.say = lambda *spoken, **by: captions(say(*spoken, **by))
    teacher.begin = begin
    return teacher


def test_the_class_can_read_what_the_teacher_says(teacher, database):
    assert teacher.say("Today we talk about plants.") == []  # They are off at first.
    teacher.say("Ana, show captions.")
    assert [e.message for e in teacher.events if isinstance(e, Outcome)] == [
        "I'm showing what you say."
    ]
    assert any(
        isinstance(e, ModeChanged) and "Showing your words" in e.explanation for e in teacher.events
    )
    assert teacher.say("Today we talk about plants.") == [Caption("Today we talk about plants.")]
    heard = " ".join(entry.heard for entry in database.history())
    assert "captions" in heard and "plants" not in heard


def test_commands_still_work_and_are_not_shown(teacher):
    teacher.say("Ana, show captions.")
    assert teacher.say("Ana, next slide.") == [Caption("")]
    assert teacher.say("Next slide.") == [Caption("")]
    assert teacher.impress.done == [("next",), ("next",)]


def test_nobody_else_is_shown(teacher):
    teacher.say("Ana, show captions.")
    assert teacher.say("Can I go to the toilet, please?", by="") == []  # a student
    assert teacher.say("I am only here to help today.", by="Jonah") == []
    assert teacher.say("I am the other teacher in here.", by="Mia") == []
    assert teacher.begin("Can I go to the toilet", by="") == []
    assert teacher.begin("I am only here to help", by="Jonah") == []


def test_words_appear_while_the_teacher_speaks(teacher):
    assert teacher.begin("Today we talk about") == []
    teacher.say("Ana, show captions.")
    assert teacher.begin("Today we talk about") == [
        Caption("Today we talk about", is_finished=False)
    ]
    assert teacher.begin("Today we") == []  # It may still become a command.
    assert teacher.begin("Today we talk about", is_sure=False) == []
    assert teacher.begin("Ana, open my grades of") == []
    assert teacher.begin("Go to the next slide") == []
    assert teacher.say("Go to the next slide") == [Caption("")]


def test_they_need_voice_recognition(teacher, database):
    database.set("recognition.mode", "general")
    teacher.assistant.load(teacher.assistant._own)
    teacher.say("Ana, show captions.")
    (outcome,) = [event for event in teacher.events if isinstance(event, Outcome)]
    assert outcome.kind == "failed" and "Turn on Voice Recognition" in outcome.message
    assert not teacher.assistant.runner.captions.is_on


def test_without_voice_recognition_they_go_silent(teacher, database):
    teacher.say("Ana, show captions.")
    database.set("recognition.mode", "general")
    teacher.assistant.load(teacher.assistant._own)
    assert teacher.say("Today we talk about plants.") == []
    assert teacher.begin("Today we talk about plants") == []


def test_they_work_together_with_lesson_notes(teacher, tmp_path, monkeypatch):
    monkeypatch.setattr("voiceassist.actions.lesson_notes.known_folder", lambda _: tmp_path)
    teacher.say("Ana, take notes.")
    teacher.say("Ana, show captions.")
    explained = [event.explanation for event in teacher.events if isinstance(event, ModeChanged)]
    assert "Taking notes" in explained[-1] and "Showing your words" in explained[-1]
    assert teacher.begin("Today we talk about") != []
    assert teacher.say("Today we talk about plants.") == [Caption("Today we talk about plants.")]
    assert teacher.assistant.runner.mode._paragraphs[-1].text == "Today we talk about plants."


def test_dictated_words_are_not_shown(teacher):
    teacher.say("Ana, show captions.")
    teacher.say("Ana, start dictation.")
    assert teacher.begin("Dear parents, the grades") == []
    assert teacher.say("Dear parents, the grades are ready.") == []


@pytest.mark.parametrize("said", ["Ana, stop the captions.", "Ana, turn off the captions."])
def test_they_end_when_asked(teacher, said):
    teacher.say("Ana, show captions.")
    assert Caption(is_over=True) in teacher.say(said)
    assert ModeChanged("") in teacher.events
    assert teacher.say("This is only for you.") == []
    assert not any(done[0] == "press" for done in teacher.desktop.done)  # no key for a video


def test_they_end_when_it_falls_asleep_or_is_forgotten(teacher):
    captions, now = teacher.assistant.runner.captions, [0.0]
    teacher.say("Ana, show captions.")
    teacher.assistant._fall_asleep()
    assert not captions.is_on and Caption(is_over=True) in teacher.events
    teacher.assistant._wake_up()
    captions._clock = lambda: now[0]
    captions.do("on")
    splitter = SimpleNamespace(is_speaking=False)
    now[0] = 14 * 60
    teacher.assistant._leave_idle_mode(splitter)
    assert captions.is_on
    teacher.say("Are you ready?")
    now[0] = 28 * 60
    teacher.assistant._leave_idle_mode(splitter)
    assert captions.is_on
    now[0] = 30 * 60
    teacher.assistant._leave_idle_mode(splitter)
    assert not captions.is_on


def test_with_the_talk_button_only_captions_need_no_button(teacher, database):
    teacher.say("Ana, show captions.")
    database.set("assistant.mode", "button")
    teacher.assistant.load(teacher.assistant._own)
    assert teacher.say("Next slide.") == [Caption("Next slide.")]
    assert teacher.impress.done == []
    assert teacher.begin("Today we talk about") != []


@pytest.mark.parametrize("is_on", [True, False])
def test_long_speech_arrives_in_parts(teacher, is_on):
    if is_on:
        teacher.say("Ana, show captions.")
    microphone = FakeMicrophone()
    microphone.is_active = False
    splitter = SimpleNamespace(keep_all=None, is_speaking=False, reset=lambda: None)
    teacher.assistant.run(microphone, splitter)
    assert splitter.keep_all is is_on


def test_the_noise_meter(teacher, database):
    def say(text):
        teacher.events.clear()
        outcome = teacher.assistant.handle(f"Ana, {text}", voice="Clent")
        return outcome.message, [e for e in teacher.events if isinstance(e, NoiseMeter)]

    assert say("show the noise meter") == ("", [NoiseMeter()])
    assert say("noise limit 70") == ("More than 70 percent is too loud now.", [])
    assert database.get("noise.limit") == 70
    assert say("set the noise limit to 5 percent")[0].startswith("The noise limit must be from 10")
    assert say("hide the noise meter") == ("", [NoiseMeter(False)])


def test_in_a_terminal():
    assert as_text(Caption("Good morning.")) == "Good morning."
    assert as_text(Caption("Good", is_finished=False)) == as_text(Caption(is_over=True)) == ""
    assert "Only the window" in as_text(NoiseMeter())
