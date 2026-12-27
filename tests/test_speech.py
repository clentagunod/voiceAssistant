"""Real audio through the whole pipeline: Piper speaks, the detector and Whisper listen."""

import threading
import time

import numpy as np
import pytest
import sounddevice

from conftest import MODELS
from voiceassist.audio.enroll import SENTENCES, Enrollment
from voiceassist.audio.recorder import FRAME, SentenceSplitter, SpeechDetector
from voiceassist.audio.speaker import Speaker
from voiceassist.audio.transcriber import SAMPLE_RATE, Transcriber
from voiceassist.audio.voiceprint import VoicePrinter
from voiceassist.core.assistant import Ignored
from voiceassist.core.recognition import VoiceCheck, load_reference_voices
from voiceassist.models import EXTRA_FILES
from voiceassist.system import wait_for

pytestmark = pytest.mark.models


@pytest.fixture(scope="module")
def speaker():
    return Speaker(MODELS / "piper" / "en_US-hfc_female-medium.onnx")


@pytest.fixture(scope="module")
def transcriber():
    return Transcriber(MODELS / "whisper-small.en", threads=6)


def speak(speaker, text, pitch=1.0):
    """Speech as a microphone would record it. Another pitch sounds like another person."""
    audio, rate = speaker.synthesize(text, 1.0, 1.0)
    step = rate * pitch / SAMPLE_RATE
    return np.interp(np.arange(int(audio.size / step)) * step, np.arange(audio.size), audio)


@pytest.fixture
def say_to(make_assistant, embedder, transcriber, speaker):
    """Play sentences to an assistant as microphone audio, with a little room noise."""
    return play_to(make_assistant(embed=embedder, transcribe=transcriber), speaker)


def play_to(assistant, speaker):
    splitter = SentenceSplitter(SpeechDetector(), pause_ms=600)
    noise = np.random.default_rng(0)

    def say(text, pitch=1.0):
        speech = speak(speaker, text, pitch)
        quiet = np.zeros(SAMPLE_RATE)
        sound = np.concatenate([quiet, speech * 0.5, quiet])
        sound = (sound + noise.normal(0, 0.005, sound.size)).astype(np.float32)
        for start in range(0, sound.size - FRAME, FRAME):
            sentence = splitter.feed(sound[start : start + FRAME])
            if sentence is not None:
                assistant._hear(sentence)
        return assistant.test.runner.ran

    return say


@pytest.mark.parametrize(
    ("spoken", "action"),
    [
        ("Ana, open our lesson today.", "file.open"),
        ("Ana, next slide please.", "presentation.next"),
        ("Ana, neck slide.", "presentation.next"),
        ("Ana, go back.", "presentation.previous"),
        ("Ana, close the presentation.", "presentation.close"),
    ],
)
def test_spoken_commands(say_to, spoken, action):
    assert say_to(spoken) == [action]


def test_a_lecture_triggers_nothing(say_to):
    for sentence in (
        "Plants make their own food using sunlight and water.",
        "Next, let us look at what happens inside the leaf.",
        "Please open your books to page twelve.",
        "Who can tell me the last step?",
    ):
        assert say_to(sentence) == []


@pytest.mark.recognition
def test_only_the_saved_voice_is_obeyed(make_assistant, database, embedder, transcriber, speaker):
    voiceprint = VoicePrinter(MODELS / EXTRA_FILES["recognition"][0].path)
    enrollment = Enrollment(voiceprint)
    for sentence in SENTENCES:
        assert enrollment.add(speak(speaker, sentence).astype(np.float32) * 0.5) == ""
    database.save_voice(enrollment.result("Clent"))
    database.set("recognition.mode", "voice")
    assistant = make_assistant(
        embed=embedder,
        transcribe=transcriber,
        recognize=VoiceCheck(database, voiceprint, load_reference_voices()),
    )
    say = play_to(assistant, speaker)

    assert say("Ana, next slide please.", pitch=0.8) == []
    assert assistant.test.events[-1] == Ignored()
    assert database.history() == []
    assert say("Next slide please.") == ["presentation.next"]
    assert say("Plants make their own food using sunlight.") == ["presentation.next"]
    assert say("Go back.") == ["presentation.next", "presentation.previous"]


def cut_off(speaker, text, seconds):
    speech = np.concatenate([np.zeros(4800), speak(speaker, text)])
    return speech[: int(seconds * SAMPLE_RATE)].astype(np.float32)


@pytest.mark.parametrize("seconds", [0.7, 1.2, 1.9])
def test_unfinished_sentences_are_not_filled_in_with_commands(
    transcriber, speaker, commands, seconds
):
    transcriber.set_expected_phrases("Ana", [p for c in commands for p in c.phrases])
    audio = cut_off(speaker, "Ana, greet all of the students in the class.", seconds)
    for text in (transcriber.preview(audio), transcriber(audio)):
        assert "slide" not in text.lower()
        assert len(text) < 60


def test_repeated_text_is_thrown_away(transcriber, monkeypatch):
    """What Whisper produced once on half a sentence. It must never reach the matcher."""

    class Segment:
        no_speech_prob, avg_logprob = 0.0, -0.1

        def __init__(self, text, ratio):
            self.text, self.compression_ratio = text, ratio

    def result(segment):
        return lambda *_, **__: ([segment], None)

    model = transcriber._model
    looped = "Ana, go to the next slide. " * 7
    monkeypatch.setattr(model, "transcribe", result(Segment(looped, 6.0)))
    assert transcriber(np.zeros(1600, np.float32)) == ""
    monkeypatch.setattr(model, "transcribe", result(Segment("Ana, next slide.", 0.8)))
    assert transcriber(np.zeros(1600, np.float32)) == "Ana, next slide."


def test_silence_and_noise_give_no_text(transcriber):
    transcriber.set_expected_phrases("Ana", ["next slide", "go back"])
    noise = np.random.default_rng(1).normal(0, 0.02, 2 * SAMPLE_RATE).astype(np.float32)
    assert transcriber(noise) == ""
    assert transcriber(np.zeros(2 * SAMPLE_RATE, np.float32)) == ""


def test_speaking_can_be_stopped_from_another_thread(speaker, monkeypatch):
    """Without a sound: a stand-in takes the sound as fast as a real speaker would play it."""

    class Stream:
        played, is_aborted = 0.0, False

        def __init__(self, rate, **_):
            self.rate = rate

        def __enter__(self):
            streams.append(self)
            return self

        def __exit__(self, *_):
            pass

        def write(self, block):
            time.sleep(block.size / self.rate)
            self.played += block.size / self.rate

        def abort(self):
            self.is_aborted = True

    streams = []
    monkeypatch.setattr(sounddevice, "OutputStream", Stream)
    speaking = threading.Thread(target=speaker.say, args=("One, two, three, four, five.",))
    speaking.start()
    assert wait_for(lambda: streams and streams[0].played, 5)
    speaker.hush()
    speaking.join(1)
    assert not speaking.is_alive() and streams[0].is_aborted and streams[0].played < 1
    speaker.say("Yes.")  # It is not silent forever.
    assert not streams[1].is_aborted and streams[1].played > 0.3
