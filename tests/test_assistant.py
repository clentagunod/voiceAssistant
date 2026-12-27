import threading
from itertools import pairwise

import numpy as np
import pytest

from conftest import FakeMicrophone, first_sample, frames
from voiceassist.actions.errors import ActionError
from voiceassist.actions.impress import ImpressError
from voiceassist.audio.recorder import FRAME, SentenceSplitter, loudness
from voiceassist.core.assistant import Outcome, Preview, Problem, State
from voiceassist.core.commands import load_commands, save_commands


def test_only_reacts_to_its_name(make_assistant, database):
    a = make_assistant()
    assert a.handle("next slide") is None
    assert a.test.runner.ran == []
    assert database.history() == []  # classroom talk is never saved
    a.handle("Ana, next slide.")
    assert a.test.runner.ran == ["presentation.next"]
    assert a.test.speaker.said == ["Next slide."]


@pytest.mark.parametrize(
    "text",
    [
        "Anna next slide",
        "So that is the cell. Ana, next slide!",
        "Next slide, Ana.",
        "Ana, next",
    ],
)
def test_ways_to_say_the_name(make_assistant, text):
    a = make_assistant()
    a.handle(text)
    assert a.test.runner.ran == ["presentation.next"]


@pytest.mark.parametrize("text", ["any next slide", "and next slide", "banana next slide"])
def test_similar_words_are_not_its_name(make_assistant, text):
    a = make_assistant()
    assert a.handle(text) is None


def test_name_alone_waits_for_the_command(make_assistant):
    a = make_assistant()
    assert a.handle("Hey Ana").message == "Yes?"
    a.handle("next slide")
    assert a.test.runner.ran == ["presentation.next"]
    assert a.handle("next slide") is None  # only one command per "Yes?"


def test_waiting_ends_after_the_time_limit(make_assistant):
    a = make_assistant()
    a.handle("Ana")
    a.test.clock.now += 9
    assert a.handle("next slide") is None


def unsure(assistant):
    """Make the next sentence land between "ask" and "run"."""
    assistant._matcher.run_score = 1.0
    outcome = assistant.handle("Ana, next slidey")
    assert outcome.kind == "asked"
    assert assistant.test.runner.ran == []


def test_unclear_command_asks_first_then_runs_on_yes(make_assistant):
    a = make_assistant()
    unsure(a)
    assert a.test.speaker.said == ["Did you mean: next slide?"]
    a.handle("Yes, please.")
    assert a.test.runner.ran == ["presentation.next"]


def test_no_cancels(make_assistant):
    a = make_assistant()
    unsure(a)
    assert a.handle("no").kind == "cancelled"
    assert a.handle("yes") is None
    assert a.test.runner.ran == []


def test_new_command_replaces_the_question(make_assistant):
    a = make_assistant()
    unsure(a)
    a.handle("okay go back")
    assert a.test.runner.ran == ["presentation.previous"]


def test_late_yes_does_nothing(make_assistant):
    a = make_assistant()
    unsure(a)
    a.test.clock.now += 9
    assert a.handle("yes") is None
    assert a.test.runner.ran == []


def test_always_mode_stays_silent_on_normal_speech(make_assistant, database):
    database.set("assistant.mode", "always")
    a = make_assistant()
    assert a.handle("plants need water") is None
    assert a.test.speaker.said == []
    assert database.history() == []
    a.handle("next slide")
    assert a.test.runner.ran == ["presentation.next"]


@pytest.mark.parametrize("error", [ActionError("No file."), ImpressError("No file.")])
def test_failures_are_spoken_and_saved(make_assistant, database, error):
    a = make_assistant()
    a.test.runner.error = error
    assert a.handle("Ana, next slide").kind == "failed"
    assert a.test.speaker.said == ["No file."]
    assert database.history()[0].outcome == "failed"


def test_broken_speaker_does_not_stop_the_command(make_assistant):
    a = make_assistant()
    a._speaker = type("Broken", (), {"say": lambda *_: 1 / 0})()
    assert a.handle("Ana, next slide").kind == "done"
    assert any(isinstance(e, Problem) for e in a.test.events)


def test_new_phrase_works_at_once_and_after_restart(make_assistant, data, commands):
    a = make_assistant()
    assert a.handle("Ana, abracadabra").kind == "unknown"
    commands[1].phrases.append("abracadabra")
    save_commands(data / "commands.json", commands)
    a.load(load_commands(data / "commands.json"))
    a.handle("Ana, abracadabra")
    assert a.test.runner.ran == ["presentation.next"]


def test_splitter_returns_one_sentence_after_a_pause():
    splitter = SentenceSplitter(first_sample, pause_ms=320)
    results = [splitter.feed(f) for f in frames((0, 20), (1, 30), (0, 5), (1, 10), (0, 12))]
    sentences = [r for r in results if r is not None]
    assert len(sentences) == 1
    assert sentences[0].size == (9 + 30 + 5 + 10 + 10) * FRAME


def test_splitter_ignores_clicks_and_limits_length():
    splitter = SentenceSplitter(first_sample, pause_ms=320)
    assert all(splitter.feed(f) is None for f in frames((0, 5), (1, 3), (0, 30)))
    results = [splitter.feed(f) for f in frames((1, 2000), (0, 12))]
    assert max(r.size for r in results if r is not None) <= 8 * 16_000


def run_in_thread(assistant, microphone):
    splitter = SentenceSplitter(first_sample, pause_ms=320)
    thread = threading.Thread(target=assistant.run, args=(microphone, splitter))
    thread.start()
    return thread


def test_loop_hears_acts_and_stops_by_voice(make_assistant):
    spoken = iter(["Ana, stop listening"])
    a = make_assistant(transcribe=lambda _: next(spoken))
    run_in_thread(a, FakeMicrophone(frames((0, 5), (1, 20), (0, 15)))).join(5)
    assert a.test.runner.ran == ["assistant.stop"]
    assert a.test.events[0] is State.WAITING
    assert a.test.events[-1] is State.STOPPED


def run_until_quiet(assistant, *parts):
    """Feed audio frame by frame, as fast as the assistant takes it, then stop."""
    microphone, splitter = FakeMicrophone(), SentenceSplitter(first_sample, pause_ms=320)
    for frame in frames(*parts):
        if splitter.feed(frame) is None:
            assistant._preview(microphone, splitter, FRAME)
    return [event.text for event in assistant.test.events if isinstance(event, Preview)]


def test_words_appear_while_still_speaking(make_assistant):
    a = make_assistant(transcribe=lambda audio: str(audio.size / 16_000))
    a.live_words = True
    heard = [float(text) for text in run_until_quiet(a, (0, 20), (1, 90))]  # 2.9 s of speech
    assert len(heard) >= 3
    assert heard[0] < 1
    assert all(0.4 < later - earlier < 1 for earlier, later in pairwise(heard))


@pytest.mark.parametrize(("live", "mode"), [(False, "name"), (True, "button")])
def test_no_live_words_when_off_or_not_wanted(make_assistant, database, live, mode):
    database.set("assistant.mode", mode)
    a = make_assistant(transcribe=lambda _: "words")
    a.live_words = live
    assert run_until_quiet(a, (0, 20), (1, 90)) == []


def test_live_words_never_start_during_the_pause(make_assistant):
    a = make_assistant(transcribe=lambda _: "words")
    a.live_words = True
    assert run_until_quiet(a, (0, 20), (1, 10), (0, 9)) == []


def test_live_words_alone_do_nothing(make_assistant, database):
    a = make_assistant(transcribe=lambda _: "Ana, next slide")
    a.live_words = True
    assert run_until_quiet(a, (0, 20), (1, 40))
    assert a.test.runner.ran == []
    assert database.history() == []


def test_loudness_goes_from_quiet_to_clear_speech():
    assert loudness(np.zeros(FRAME, np.float32)) == 0
    assert loudness(np.zeros(0, np.float32)) == 0
    speech = np.sin(np.arange(FRAME) / 5).astype(np.float32)
    assert 0 < loudness(speech * 0.02) < loudness(speech * 0.1) < 1
    assert loudness(speech) == 1


def test_loop_reports_a_lost_microphone(make_assistant):
    microphone = FakeMicrophone()
    microphone.is_active = False
    a = make_assistant()
    run_in_thread(a, microphone).join(5)
    assert Problem("The microphone was disconnected.") in a.test.events


def test_button_mode_ignores_speech_until_pressed(make_assistant, database):
    database.set("assistant.mode", "button")
    a = make_assistant(transcribe=lambda _: "next slide")
    audio = np.zeros(FRAME, np.float32)
    assert a._hear(audio) is False
    a._be_attentive()
    assert a._hear(audio) is True
    assert a.test.runner.ran == ["presentation.next"]


def test_typed_text_needs_no_name(make_assistant):
    a = make_assistant()
    a.submit_text("next slide")
    a._run_requests()
    assert [e.kind for e in a.test.events if isinstance(e, Outcome)] == ["done"]
