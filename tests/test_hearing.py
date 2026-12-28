"""From sound to words: the name is found, and commands that nobody gave are not."""

import av
import numpy as np
import pytest

from conftest import MODELS, PROJECT_ROOT, FakeRunner, word_vectors
from voiceassist.actions.library import Library
from voiceassist.audio.transcriber import SAMPLE_RATE, Transcriber
from voiceassist.core.assistant import Assistant
from voiceassist.core.hearing import Hearing, Name
from voiceassist.core.matcher import Decision, Matcher

FOLDER = PROJECT_ROOT / "tests" / "recordings"
RECORDINGS = sorted(FOLDER.glob("talk_*.opus"))
FILIPINO = sorted(FOLDER.glob("filipino_*.opus"))


@pytest.fixture
def name():
    return Name("Ana", ["Anna", "Hannah", ""])


@pytest.mark.parametrize(
    ("text", "command"),
    [
        ("Ana, next slide.", "next slide."),
        ("Hey Hannah, go back", "go back"),
        ("AnaMute.", "Mute."),
        ("hey AnnaNext slide", "Next slide"),
        ("Next slide, Ana", "next slide"),
        ("Hey Ana!", ""),
    ],
)
def test_the_name_is_split_off(name, text, command):
    assert name.split_off(text) == (command, True)


@pytest.mark.parametrize("text", ["Anaconda", "Banana Split", "any slide", "YouTube", ""])
def test_other_words_are_not_the_name(name, text):
    assert name.split_off(text) == (text, False)


@pytest.mark.parametrize("text", ["And a next slide", "Oh no, what time is it", "On a volume up"])
def test_a_misheard_name_gets_a_second_look(name, text):
    assert name.may_begin(text)


@pytest.mark.parametrize("text", ["Plants make their own food", "Please sit down", "The end", ""])
def test_most_sentences_need_none(name, text):
    assert not name.may_begin(text)


class TwoOpinions:
    """Stands in for Whisper: what it hears at first, and what it hears the second time."""

    def __init__(self, first, second):
        self.first, self.second, self.asked = first, second, ""

    def __call__(self, _audio):
        return self.first

    def expecting(self, _audio):
        self.asked = "expecting"
        return self.second

    def plain(self, _audio):
        self.asked = "plain"
        return self.second


def hear(name, first, second="", seconds=2.0, fits=lambda _: True, needs_name=lambda _: False):
    opinions = TwoOpinions(first, second)
    audio = np.zeros(int((seconds + 0.9) * SAMPLE_RATE), np.float32)
    return Hearing(opinions, name, fits, needs_name)(audio), opinions.asked


def test_a_misheard_name_is_corrected(name):
    heard = hear(name, "And a next slide.", "Ana, next slide.")
    assert heard == ("Ana, next slide.", "expecting")


def test_the_second_opinion_needs_a_reason(name):
    assert hear(name, "Ana, go back.", "Ana, next slide.") == ("Ana, go back.", "")
    assert hear(name, "Please sit down.", "Ana, next slide.") == ("Please sit down.", "")
    assert hear(name, "", "Ana, next slide.") == ("", "")


def test_the_second_opinion_must_agree(name):
    said = "And all of them went home."
    assert hear(name, said, "Ana, go to the next slide.") == (said, "expecting")
    said = "And I will see you there."
    assert hear(name, said, "Ana, will see you there.", fits=lambda _: False)[0] == said
    assert hear(name, "And a next slide.", "next slide.")[0] == "And a next slide."


def test_a_name_that_was_left_out_is_found(name):
    """Whisper once wrote "Next slide, please." for "Ana, next slide please."."""
    first, second = "Next slide, please.", "Anna, next slide please."
    assert hear(name, first, second, needs_name=lambda _: True) == (second, "plain")
    assert hear(name, first, first, needs_name=lambda _: True) == (first, "plain")
    assert hear(name, first, second) == (first, "")  # it works without the name anyway


def test_a_call_may_be_the_name_alone(name):
    """Only while asleep, when the small model has heard the name as well."""
    opinions = TwoOpinions("Oh no.", "Ana,")
    audio = np.zeros(SAMPLE_RATE, np.float32)
    for is_called, text in ((True, "Ana,"), (False, "Oh no.")):
        assert Hearing(opinions, name, lambda _: True)(audio, is_called) == text
    opinions = TwoOpinions("In the valley of the shadow.", "Ana, open file 5.")
    assert Hearing(opinions, name, lambda _: True)(audio, True) == "In the valley of the shadow."
    opinions = TwoOpinions("I know that he is here.", "Ana,")
    assert Hearing(opinions, name, lambda _: True)(audio, True) == "I know that he is here."


@pytest.mark.parametrize(
    ("mode", "voices_only", "said", "result"),
    [
        ("name", False, "next slide", True),
        ("name", False, "plants need water", False),
        ("name", True, "next slide", False),
        ("name", True, "make it bold", True),
        ("always", False, "next slide", False),
    ],
)
def test_when_a_name_may_be_missing(make_assistant, library, mode, voices_only, said, result):
    assistant = make_assistant(library=library, others=Matcher(word_vectors, 0.72, 0.60))
    assistant.mode, assistant._saved_voices_only = mode, voices_only
    assert assistant._only_lacks_the_name(said) is result
    assistant._be_attentive()
    assert not assistant._only_lacks_the_name(said)


def test_too_few_words_for_the_time_were_made_up(name):
    assert hear(name, "Ana, go back.", seconds=7)[0] == ""
    assert hear(name, "Ana, go back.", seconds=4)[0] == "Ana, go back."


class Unsure:
    """Writes down the name, but isn't sure that anybody said it."""

    def __init__(self, text, certainty):
        self.text, self.certainty = text, certainty

    def __call__(self, _audio):
        return self.text


@pytest.mark.parametrize(
    ("text", "certainty", "is_heard"),
    [
        ("Ana Sindac Nahareng.", -0.9, False),  # Filipino, read by a model for English
        ("Ana.", -0.9, False),
        ("My name is Ana, and I teach.", -0.65, False),
        ("Ana, make it heavier.", -0.5, True),  # free wording, for the AI model
        ("Ana, next slide.", -0.9, True),  # Nobody says this by chance.
        ("Plants need water.", -0.9, True),
    ],
)
@pytest.mark.parametrize("is_called", [False, True])
def test_a_guessed_name_is_no_call(name, text, certainty, is_heard, is_called):
    ears = Unsure(text, certainty)
    hearing = Hearing(ears, name, lambda _: False, is_clear=lambda t: t == "next slide.")
    heard = hearing(np.zeros(2 * SAMPLE_RATE, np.float32), is_called)
    assert heard == (text if is_heard else "")


# --- Filipino -------------------------------------------------------------------------------


class Bilingual:
    """Hears one sentence in English and in Filipino, as Large Turbo does."""

    def __init__(self, english, filipino, knows=True):
        self.english, self.said, self.knows_filipino, self.asked = english, filipino, knows, 0

    def __call__(self, _audio):
        return self.english

    def filipino(self, _audio):
        self.asked += 1
        return self.said


@pytest.mark.parametrize(
    ("english", "filipino", "knows", "text", "asked"),
    [
        ("Anna, sue soon odd nah slide.", "Ana, susunod na slide.", True, "filipino", 1),
        ("Sue soon odd nah slide.", "Susunod na slide.", True, "filipino", 1),
        ("Ana, next slide.", "Ana, susunod na slide.", True, "english", 0),  # clear already
        ("Good morning class.", "Magandang umaga sa inyo.", True, "english", 1),  # no command
        ("Good morning class.", "", True, "english", 1),  # not Filipino
        ("Sue soon odd nah slide.", "Susunod na slide.", False, "english", 0),  # another model
    ],
)
def test_own_filipino_phrases_get_a_look_of_their_own(name, english, filipino, knows, text, asked):
    ears = Bilingual(english, filipino, knows)
    clear = {"next slide.", "susunod na slide."}
    hearing = Hearing(ears, name, lambda _: False, is_clear=lambda t: t.lower() in clear)
    heard = hearing(np.zeros(2 * SAMPLE_RATE, np.float32))
    assert heard == {"english": english, "filipino": filipino}[text] and ears.asked == asked


# --- Real recordings ------------------------------------------------------------------------


def read(path):
    with av.open(str(path)) as file:
        to_mono = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        parts = [part for frame in file.decode(audio=0) for part in to_mono.resample(frame)]
        parts += to_mono.resample(None)
    return np.concatenate([p.to_ndarray().ravel() for p in parts]).astype(np.float32) / 32768


@pytest.fixture(scope="module")
def transcriber():
    return Transcriber(MODELS / "whisper-small.en", threads=6)


# As a hint, this makes Whisper write commands that nobody gave. How often that happens depends on
# every single phrase, so the recordings are also played with the ones that are known to do it.
MISLEADING = (FOLDER / "misleading_phrases.txt").read_text().splitlines()


@pytest.fixture
def assistant(database, commands, embedder, transcriber):
    finders = Matcher(embedder, 0.72, 0.60), Matcher(embedder, 0.72, 0.60)
    return Assistant(
        database,
        commands,
        finders[0],
        FakeRunner(),
        transcribe=transcriber,
        library=Library(database),
        others=finders[1],
    )


@pytest.mark.models
@pytest.mark.parametrize("hint", ["usual", "misleading"])
@pytest.mark.parametrize("path", [*RECORDINGS, *FILIPINO], ids=lambda path: path.stem)
def test_people_who_talk_set_nothing_off(assistant, transcriber, path, hint):
    if hint == "misleading":
        transcriber.set_expected_phrases("Ana", MISLEADING)
    text = assistant._hear_words(read(path))
    for voice in ("", "Clent"):  # A saved voice needs no name, so it could set off even more.
        assert assistant.handle(text, voice=voice) is None
    assert assistant.runner.ran == []


@pytest.mark.models
def test_these_recordings_are_hard(assistant, transcriber, monkeypatch):
    """If they fool nobody any more, the test above proves nothing."""
    transcriber.set_expected_phrases("Ana", MISLEADING)
    fooled = 0
    for path in RECORDINGS[:4]:
        command, named = assistant._name.split_off(transcriber.expecting(read(path)))
        fooled += named and assistant._find(command, True).decision is Decision.RUN
    assert fooled >= 3
    monkeypatch.setattr("voiceassist.core.hearing._CERTAIN", -5)  # It believes every name.
    heard = [assistant._hear_words(read(path)) for path in FILIPINO]
    assert sum(assistant._name.split_off(text)[1] for text in heard) >= 3
