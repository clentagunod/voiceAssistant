"""Filipino: in dictation, lesson notes and the user's own phrases. Commands stay English."""

from types import SimpleNamespace

import numpy as np
import pytest

from conftest import MODELS, FakeRunner, word_vectors
from test_hearing import FOLDER, read
from voiceassist.actions.library import Library
from voiceassist.actions.modes import Mode
from voiceassist.audio import transcriber
from voiceassist.audio.transcriber import ENGLISH, FILIPINO, SAMPLE_RATE, Transcriber
from voiceassist.core.assistant import Assistant, Notice
from voiceassist.core.commands import Command
from voiceassist.core.matcher import Matcher

AUDIO = np.zeros(SAMPLE_RATE, np.float32)


class FakeWhisper:
    """A model that knows many languages, and writes down in which one it was asked to listen."""

    is_multilingual, sounds_like, broken = True, {}, False

    def __init__(self, _folder, seconds, device, **_):
        self.device, self.seconds = device, seconds
        self.model = SimpleNamespace(is_multilingual=self.is_multilingual)

    def detect_language(self, _audio):
        if self.broken and self.device == "cuda":
            raise RuntimeError("CUDA failed")
        chances = sorted(self.sounds_like.items(), key=lambda pair: -pair[1])
        return *chances[0], chances

    def transcribe(self, audio, language, **_):
        self.heard = len(audio) / SAMPLE_RATE
        text = f"{language} on {self.device}"
        return [SimpleNamespace(text=text, no_speech_prob=0, avg_logprob=0, compression_ratio=1)], 0


@pytest.fixture
def whisper(monkeypatch):
    monkeypatch.setattr(FakeWhisper, "sounds_like", {"id": 0.5, "tl": 0.3, "en": 0.1})
    monkeypatch.setattr(FakeWhisper, "broken", False)
    monkeypatch.setattr(FakeWhisper, "is_multilingual", True)
    monkeypatch.setattr(transcriber, "ShortWindowWhisper", FakeWhisper)
    monkeypatch.setattr(transcriber, "load_library", lambda: None)
    return FakeWhisper


@pytest.mark.parametrize(
    ("spoken", "sounds_like", "written", "filipino"),
    [
        ((ENGLISH,), {"tl": 0.9, "en": 0.1}, "en on cpu", ""),
        ((FILIPINO,), {"tl": 0.1, "en": 0.9}, "tl on cpu", ""),
        ((ENGLISH, FILIPINO), {"tl": 0.1, "en": 0.9}, "en on cpu", ""),
        # Indonesian sounds similar, but nobody speaks it here.
        ((ENGLISH, FILIPINO), {"id": 0.6, "tl": 0.3, "en": 0.1}, "tl on cpu", "tl on cpu"),
    ],
)
def test_the_setting_decides_what_is_written(whisper, spoken, sounds_like, written, filipino):
    whisper.sounds_like = sounds_like
    ears = Transcriber("x", 6, spoken=spoken)
    assert (ears.written(AUDIO), ears.filipino(AUDIO)) == (written, filipino)
    assert ears(AUDIO) == ears.expecting(AUDIO) == ears.plain(AUDIO) == "en on cpu"
    assert ears.preview(AUDIO) == written


@pytest.mark.parametrize(("multilingual", "seconds"), [(True, 20), (False, 10)])
def test_the_large_model_listens_to_longer_sentences(whisper, multilingual, seconds):
    whisper.is_multilingual = multilingual
    ears = Transcriber("x", 6)
    ears.plain(np.zeros(25 * SAMPLE_RATE, np.float32))
    assert ears._model.heard == ears._model.seconds == seconds


def test_a_model_for_english_only_stays_with_it(whisper):
    whisper.is_multilingual = False
    ears = Transcriber("x", 6, spoken=(FILIPINO,))
    assert not ears.knows_filipino
    assert (ears.written(AUDIO), ears.filipino(AUDIO)) == ("en on cpu", "")


def test_the_card_may_fail_while_it_listens_for_the_language(whisper):
    notices = []
    ears = Transcriber("x", 6, True, notices.append, (ENGLISH, FILIPINO))
    whisper.broken = True
    assert ears.written(AUDIO) == "tl on cpu"
    assert not ears.on_gpu and len(notices) == 1


@pytest.mark.models
@pytest.mark.parametrize(("multilingual", "told"), [(True, 0), (False, 1)])
def test_the_window_is_told_if_the_model_cannot(database, whisper, multilingual, told):
    from voiceassist.runtime import build_assistant

    whisper.is_multilingual = multilingual
    events = []
    database.set("speech.language", "both")
    build_assistant(database, events.append, speak=False)
    notices = [event for event in events if isinstance(event, Notice)]
    assert len(notices) == told and all("Large Turbo" in notice.message for notice in notices)


# --- In the assistant -----------------------------------------------------------------------


class Ears:
    """What a sentence sounds like in English, and what it says if it is Filipino."""

    knows_filipino = True

    def __init__(self):
        self.english = self.said = ""

    def __call__(self, _audio):
        return self.english

    def filipino(self, _audio):
        return self.said

    def written(self, _audio):
        return self.said or self.english


class Notes(Mode):
    def __init__(self):
        self.lines = []

    def take(self, text):
        self.lines.append(text)
        return ""


@pytest.fixture
def hear(make_assistant, library):
    """Returns the assistant, and a function that says one sentence to it."""
    ears = Ears()
    own = Command(["susunod na slide"], "presentation.next")
    assistant = make_assistant(
        library=library, others=Matcher(word_vectors, 0.72, 0.60), transcribe=ears
    )
    assistant.load([own, *assistant._own])

    def hear(english, filipino=""):
        ears.english, ears.said = english, filipino
        assistant.test.runner.ran.clear()
        assistant._hear(AUDIO)
        return assistant.test.runner.ran

    return assistant, hear


def test_own_filipino_phrases_work_next_to_the_english_ones(hear):
    _, hear = hear
    assert hear("Anna, sue soon odd nah slide.", "Ana, susunod na slide.") == ["presentation.next"]
    assert hear("Ana, next slide.") == ["presentation.next"]
    assert hear("Sue soon odd nah slide.", "Susunod na slide.") == []  # The name is still needed.
    assert hear("So many of us went home.", "Marami sa amin ang umuwi.") == []


def test_notes_are_written_in_the_language_that_was_spoken(hear):
    assistant, hear = hear
    notes = Notes()
    assistant.runner.mode = notes
    assistant._follow_mode()
    hear("Mag and dang oo maga.", "Magandang umaga sa inyong lahat.")
    hear("", "Marami sa amin ang umuwi.")  # As English, this was nothing at all.
    hear("Plants need water.")
    assert notes.lines == [
        "Magandang umaga sa inyong lahat.",
        "Marami sa amin ang umuwi.",
        "Plants need water.",
    ]
    assert hear("Anna, sue soon odd nah slide.", "Ana, susunod na slide.") == ["presentation.next"]
    assert len(notes.lines) == 3  # A command is no note.


# --- Real voices ----------------------------------------------------------------------------


@pytest.mark.models
@pytest.mark.filipino
def test_an_own_phrase_said_by_a_real_person(database, embedder):
    said = "noong tumigil ang labanan"
    own = [Command([p], "assistant.say", reply=p) for p in ("susunod na slide", said)]
    assistant = Assistant(
        database,
        own,
        Matcher(embedder, 0.72, 0.60),
        FakeRunner(),
        transcribe=Transcriber(MODELS / "whisper-large-v3-turbo", 6, spoken=(ENGLISH, FILIPINO)),
        library=Library(database),
        others=Matcher(embedder, 0.72, 0.60),
    )
    heard = assistant._hear_words(read(FOLDER / "phrase.opus"))
    assert assistant.handle(heard, voice="Clent").message == said
