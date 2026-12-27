"""Asleep it does nothing until its name is called. That must be reliable and cost very little."""

import threading
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import MODELS, FakeMicrophone, first_sample, frames, word_vectors
from voiceassist.audio.recorder import SentenceSplitter
from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.audio.wake import NameSpotter
from voiceassist.core.assistant import Heard, State
from voiceassist.core.hearing import Name
from voiceassist.core.matcher import Matcher
from voiceassist.core.recognition import Recognized

AUDIO = np.zeros(SAMPLE_RATE, np.float32)


class Ears:
    """Stands in for both speech models. `says` is what is said to it next."""

    def __init__(self):
        self.says, self.is_resting, self.used = "", False, []

    def __call__(self, _audio):
        self.used.append("large")
        self.is_resting = False
        return self.says

    def may_be_called(self, _audio, name):
        self.used.append("small")
        return name.split_off(self.says)[1]

    def rest(self):
        self.is_resting = True


@pytest.fixture
def ears():
    return Ears()


@pytest.fixture
def model():
    """Stands in for the AI model, which holds a lot of memory."""
    model = SimpleNamespace(is_resting=False, is_getting_ready=False)
    model.offer = lambda _: setattr(model, "is_resting", False)
    model.rest = lambda: setattr(model, "is_resting", True)
    return model


@pytest.fixture
def make_sleeper(make_assistant, library, ears, model):
    def make(begin=True, **extra):
        assistant = make_assistant(
            transcribe=ears,
            may_be_called=ears.may_be_called,
            library=library,
            others=Matcher(word_vectors, 0.72, 0.60),
            language=model,
            asleep=True,
            **extra,
        )
        if begin:  # as run() does
            assistant._fall_asleep()
            assistant.test.events.clear()
        return assistant

    return make


def say(assistant, ears, text):
    ears.says, ears.used = text, []
    return assistant._hear(AUDIO)


def test_asleep_it_rests_and_ignores_everything_else(make_sleeper, ears, model, database):
    assistant = make_sleeper()
    assert ears.is_resting and model.is_resting
    for text in ("next slide", "Plants need water.", "Stop listening."):
        assert not say(assistant, ears, text)
        assert ears.used == ["small"]  # The large model stays off.
    assert assistant.test.runner.ran == assistant.test.events == database.history() == []


@pytest.mark.parametrize("call", ["Ana.", "Hey Ana!", "Ana, wake up.", "Ana, start listening."])
def test_its_name_wakes_it(make_sleeper, ears, model, call):
    assistant = make_sleeper()
    assert say(assistant, ears, call)
    assert State.WAITING in assistant.test.events
    assert assistant.test.speaker.said in (["Yes?"], [])
    assert not model.is_resting
    say(assistant, ears, "Ana, next slide.")
    assert assistant.test.runner.ran[-1] == "presentation.next"


def test_a_command_can_follow_the_name_at_once(make_sleeper, ears):
    assistant = make_sleeper()
    assert say(assistant, ears, "Ana, next slide.")
    assert assistant.test.runner.ran == ["presentation.next"]
    assert not assistant._is_asleep


@pytest.mark.parametrize("talk", ["Ana was late today.", "Ana and Ben, sit down please."])
def test_talking_about_someone_called_ana_does_not_wake_it(make_sleeper, ears, model, talk):
    assistant = make_sleeper()
    assert not say(assistant, ears, talk)
    assert ears.used[:2] == ["small", "large"]
    assert ears.is_resting and model.is_resting
    assert assistant._is_asleep and assistant.test.events == []


def test_stop_listening_puts_it_to_sleep_and_turn_off_ends_it(make_sleeper, ears):
    assistant = make_sleeper()
    say(assistant, ears, "Ana, wake up.")
    say(assistant, ears, "Ana, stop listening.")
    assert assistant._is_asleep and not assistant._stop.is_set()
    say(assistant, ears, "Ana, turn off completely.")
    assert assistant._stop.is_set()


@pytest.mark.parametrize("change", [{"standby.enabled": False}, {"assistant.mode": "button"}])
def test_if_it_may_not_wait_for_its_name_it_really_stops(
    make_assistant, database, ears, commands, change
):
    database.set_many(change)
    assistant = make_assistant(transcribe=ears, may_be_called=ears.may_be_called)
    assert not assistant.can_sleep
    say(assistant, ears, "Ana, stop listening.")
    assistant.sleep()
    assistant._run_requests()
    assert assistant._stop.is_set()


def test_the_circle_and_the_keyboard_wake_it_too(make_sleeper):
    assistant = make_sleeper()
    assistant.wake()
    assistant._run_requests()
    assert not assistant._is_asleep
    assistant._fall_asleep()
    assistant.press_talk()
    assistant._run_requests()
    assert not assistant._is_asleep and assistant._is_attentive()


def test_it_can_start_asleep(make_sleeper, ears, model):
    model.offer = lambda _: pytest.fail("The AI model is not needed yet.")
    assistant = make_sleeper(begin=False)
    model.offer = lambda _: None
    ears.says = "Ana, turn off completely."
    splitter = SentenceSplitter(first_sample, pause_ms=320)
    microphone = FakeMicrophone(frames((0, 5), (1, 20), (0, 15)))
    thread = threading.Thread(target=assistant.run, args=(microphone, splitter))
    thread.start()
    thread.join(5)
    states = [event for event in assistant.test.events if isinstance(event, State)]
    assert (states[0], states[-1]) == (State.ASLEEP, State.STOPPED)
    assert State.HEARING not in states[: states.index(State.WAITING)]


# --- Only saved voices ----------------------------------------------------------------------


class Doorman:
    """Stands in for the voice check. `who` is how well the next sentence fits a saved voice."""

    who = ""

    def __call__(self, _audio, short_answer):
        is_sure = self.who == "sure"
        return Recognized("Clent", 0.5, is_sure or (short_answer and self.who == "maybe"), is_sure)

    def reload(self):
        pass


@pytest.fixture
def doorman():
    return Doorman()


@pytest.fixture
def guarded(make_sleeper, database, doorman):
    make_saved_voice(database)
    return make_sleeper(recognize=doorman)


def make_saved_voice(database):
    from voiceassist.storage.database import SavedVoice

    database.save_voice(SavedVoice("Clent", "test", b""))
    database.set("recognition.mode", "voice")


def test_a_stranger_cannot_wake_it(guarded, ears, doorman):
    doorman.who = "stranger"
    assert not say(guarded, ears, "Ana.")
    assert ears.used == ["small"] and guarded._is_asleep


def test_a_short_call_wakes_it_but_the_command_needs_proof(guarded, ears, doorman):
    doorman.who = "maybe"
    assert not say(guarded, ears, "Ana, next slide.")  # Not on the strength of a guess.
    assert say(guarded, ears, "Ana.")
    assert not say(guarded, ears, "Next slide.")
    assert guarded.test.runner.ran == []
    doorman.who = "sure"
    assert say(guarded, ears, "Next slide.")
    assert guarded.test.runner.ran == ["presentation.next"]
    assert guarded.test.events[-1] == State.SPEAKING
    heard = [event for event in guarded.test.events if isinstance(event, Heard)]
    assert heard[-1].voice == "Clent"


# --- The small model ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spotter():
    return NameSpotter(MODELS / "whisper-tiny.en")


@pytest.fixture(scope="module")
def speaker():
    from voiceassist.audio.speaker import Speaker

    return Speaker(MODELS / "piper" / "en_US-hfc_female-medium.onnx")


@pytest.mark.models
def test_the_small_model_hears_its_name(spotter, speaker):
    from test_speech import speak

    name, quiet = Name("Ana", ["Anna", "Hannah", "Ann", "Onna"]), np.zeros(4800)

    def hears(text):
        audio = np.concatenate([quiet, speak(speaker, text), quiet]).astype(np.float32)
        return spotter(audio, name)

    assert all(map(hears, ["Ana!", "Hey Ana.", "Ana, wake up.", "Ana, next slide please."]))
    assert not any(map(hears, ["Next slide please.", "Plants need water.", "Good morning class."]))


@pytest.mark.models
def test_long_sentences_are_not_even_read(spotter, monkeypatch):
    monkeypatch.setattr(spotter, "_model", None)
    assert not spotter(np.zeros(8 * SAMPLE_RATE, np.float32), Name("Ana"))
