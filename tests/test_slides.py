"""Finding a slide by its words, what is on the next one, and the notes for the teacher."""

import pytest

from conftest import FakeDesktop, word_vectors
from voiceassist.actions.errors import ActionError
from voiceassist.actions.library import Library
from voiceassist.actions.runner import ActionRunner
from voiceassist.actions.slides import Slides, SlideText, best_slides
from voiceassist.core.matcher import Matcher
from voiceassist.core.rights import SLIDES
from voiceassist.storage.database import SavedVoice

DECK = [
    SlideText("Photosynthesis", "Photosynthesis\nHow plants make their own food"),
    SlideText("What plants need", "What plants need\nSunlight\nWater\nCarbon dioxide"),
    SlideText("What happens", "What happens\nLeaves capture sunlight with chlorophyll."),
    SlideText(
        "Water", "Water\nIt comes from the roots.", "Show the glass with the plant.\nAsk Ben."
    ),
    SlideText("", ""),  # only a picture
    SlideText(
        "Homework", "Homework\nRead page twelve\nExercise 3 on page 14", "Collect it on Friday."
    ),
]


class Slideshow:
    def __init__(self, deck=DECK, at=0):
        self.deck, self.at = deck, at

    def slides(self):
        return self.at, self.deck

    def slide(self, is_next):
        index = self.at + is_next
        return self.deck[index] if index < len(self.deck) else None

    def go_to(self, number):
        self.at = number - 1

    def __getattr__(self, name):
        return lambda *_: None


@pytest.mark.parametrize(
    ("said", "slides"),
    [
        ("chlorophyll", [2]),
        ("Photosynthesis.", [0]),
        ("photo synthesis", [0]),  # as speech recognition may write it
        ("clorophyl", [2]),
        ("water", [3]),  # The title counts more than the list on slide 2.
        ("what plants need", [1]),
        ("carbon dioxide", [1]),
        ("the leaf", []),  # "leaves" is another word
        ("sunlight", [1, 2]),
        ("exercise three", [5]),
        ("page 14", [5]),
        ("glass with the plant", [3]),  # only in the notes
        ("homework for friday", [5]),
        ("volcanoes", []),
        ("the history of the philippines", []),
        ("it", [3]),
    ],
)
def test_the_slide_is_found_by_its_words(said, slides):
    assert best_slides(said, DECK) == slides


def test_it_goes_there_and_on_to_the_next_that_fits():
    show = Slideshow()
    slides = Slides(show)
    assert slides.do("find", "chlorophyll") == "Slide 3."
    assert show.at == 2
    assert slides.do("find", "chlorophyll") == "This is the only slide about that."
    assert slides.do("find", "sunlight") == "Slide 2. 1 more slide fits."
    assert slides.do("find", "sunlight") == "Slide 3. 1 more slide fits."
    assert slides.do("find", "sunlight") == "Slide 2. 1 more slide fits."
    with pytest.raises(ActionError, match="no slide about that"):
        slides.do("find", "volcanoes")
    assert show.at == 1  # It stays where it is.


def test_what_is_on_the_next_slide():
    slides = Slides(Slideshow(at=2))
    assert slides.do("next", None) == "Water. It comes from the roots."
    with pytest.raises(ActionError, match="no text on the next slide"):
        Slides(Slideshow(at=3)).do("next", None)
    with pytest.raises(ActionError, match="last slide"):
        Slides(Slideshow(at=5)).do("next", None)
    long = SlideText("Rules", "Rules\n" + "\n".join(["Raise your hand before you speak"] * 40))
    said = Slides(Slideshow([SlideText(), long])).do("next", None)
    assert said.startswith("Rules. Raise your hand") and len(said) < 350


@pytest.fixture
def assistant(make_assistant, database, menu):
    assistant = make_assistant(library=Library(database), others=Matcher(word_vectors, 0.72, 0.60))
    assistant.test.show = Slideshow()
    assistant.runner = ActionRunner(database, assistant.test.show, desktop=FakeDesktop())
    return assistant


def test_whole_sentences(assistant, database):
    said = assistant.handle("Ana, go to the slide about chlorophyll.")
    assert said.message == "Slide 3." and assistant.test.show.at == 2
    assert assistant.handle("Ana, what is on the next slide?").message.startswith("Water. It comes")
    assert assistant.handle("Ana, find a slide").message.startswith("Which slide?")
    assert assistant.handle("homework").message == "Slide 6."
    history = " ".join(f"{entry.heard} {entry.reply}" for entry in database.history())
    assert "chlorophyll" in history and "roots" not in history  # not what is written there


def test_without_the_name_nothing_moves(assistant):
    assert assistant.handle("Go to the slide about chlorophyll.", voice="Clent") is None
    assert assistant.test.show.at == 0


def test_a_student_who_helps_finds_slides_but_not_the_notes(assistant, database):
    database.save_voice(SavedVoice("Jonah", b"", "", rights=SLIDES))
    assistant.load([])
    assert assistant.handle("Ana, go to the slide about water", voice="Jonah").kind == "done"
    for private in ("read my slide notes", "what is on the next slide"):
        assert assistant.handle(f"Ana, {private}", voice="Jonah").kind == "failed"


def test_the_notes_are_read_aloud(assistant):
    read, show = [], assistant.test.show
    assistant.runner.abilities.speak = read.append
    outcome = assistant.handle("Ana, read my slide notes.")
    assert (outcome.kind, outcome.message) == ("failed", "This slide has no notes.")
    assert assistant.runner.mode is None
    show.at = 3
    assistant.runner._computer._reader._sleep = lambda _: None
    assert assistant.handle("Ana, read my slide notes.").kind == "done"
    assistant.runner.mode._thread.join(5)
    assert read[1:] == ["Show the glass with the plant.", "Ask Ben."]
