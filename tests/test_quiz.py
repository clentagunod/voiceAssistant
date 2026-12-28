"""A quiz from the slides: only questions that hold, in a document with an answer key."""

import random
import re
import threading
import zipfile
from types import SimpleNamespace

import pytest

from voiceassist.actions import document, quiz
from voiceassist.actions.abilities import Abilities
from voiceassist.actions.errors import ActionError
from voiceassist.actions.quiz import Part, Quizzes, parts_of, read_questions
from voiceassist.actions.slides import SlideText
from voiceassist.system import wait_for

PLANTS = [
    (1, SlideText("Photosynthesis", "Photosynthesis\nHow plants make their food")),
    (2, SlideText("Chlorophyll", "Chlorophyll\nThe green pigment in the leaves\nIt absorbs light")),
    (4, SlideText("", "What plants make\nSugar and oxygen for everyone")),
    (5, SlideText("Homework", "Homework\nAnswer the questions in your notebook")),
]
PIGMENT = ("What is the green pigment?", "Chlorophyll", "Sugar", "Oxygen", "Water")
GAS = ("What gas do plants give us?", "Oxygen", "Helium", "Neon", "Methane")
WRONG = ("Where do fish live?", "On trees", "In lakes", "In rivers", "In the sea")


def written(*questions):
    """What the model writes, with the right answer first."""
    return "\n".join(
        f"Question: {text}\nRight: {right}\n" + "\n".join(f"Wrong: {other}" for other in others)
        for text, right, *others in questions
    )


def dice():
    return random.Random(1)  # noqa: S311 - always the same, for a test


class FakeModel:
    """Writes what it is given, and knows every answer apart from those in `doubts`."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.asked, self.checked, self.doubts = [], [], set()
        self.may_go_on = threading.Event()
        self.may_go_on.set()

    def __call__(self, task, text, _tokens, grammar):
        self.may_go_on.wait(5)
        if grammar == "root ::= [A-D]":
            question = re.search("Question: (.+)", text)[1]
            self.checked.append(question)
            if question in self.doubts:
                return "none"
            right = next(right for asked, right, *_ in (PIGMENT, GAS, WRONG) if asked == question)
            return re.search(rf"^([A-D])\. {right}$", text, re.MULTILINE)[1]
        self.asked.append(SimpleNamespace(task=task, text=text, grammar=grammar))
        return self.replies.pop(0) if self.replies else ""


@pytest.fixture
def documents(tmp_path, monkeypatch):
    folder = tmp_path / "Documents"
    folder.mkdir()
    monkeypatch.setattr(quiz, "known_folder", lambda _: folder)
    return folder / "Quizzes"


@pytest.fixture
def make(documents):
    """Returns a function that prepares the slides and the model."""

    def make(*replies, slides=PLANTS, level="anyone", **abilities):
        model = FakeModel(*replies)
        abilities = Abilities(**{"think": model, "can_think": lambda: True, **abilities})
        office = SimpleNamespace(presentation=lambda: slides)
        quizzes = Quizzes(office, abilities, {"answers.level": level}.get, dice())
        quizzes.model = model
        return quizzes

    return make


def text_of(path):
    with zipfile.ZipFile(path) as archive:
        content = archive.read("content.xml").decode().replace("<text:line-break/>", "\n")
    return [line for line in re.sub(r"<[^>]+>", "", content).split("\n") if line.strip()]


def test_a_quiz_is_written_into_a_document(make, documents):
    quizzes = make(written(PIGMENT, GAS))
    assert quizzes.do("make", 2) == (
        "I'm writing a quiz with 2 questions. I'll tell you when it's ready."
    )
    assert wait_for(quizzes.errand.news, 5) == (
        "Your quiz with 2 questions is ready. Check it before you use it. “Open the quiz” shows it."
    )
    (path,) = documents.glob("*.odt")
    assert re.fullmatch(r"Quiz \d{4}-\d\d-\d\d \d\d-\d\d\.odt", path.name)
    lines = text_of(path)
    assert lines[0] == "Quiz: Photosynthesis"
    assert lines[1].startswith("Name: ____") and lines[1].endswith("Score: ____ / 2")
    first, key = lines.index("1. What is the green pigment?"), lines.index("Answer key")
    choices = lines[first + 1 : first + 5]
    assert sorted(choice[:3] for choice in choices) == ["A. ", "B. ", "C. ", "D. "]
    assert {choice[3:] for choice in choices} == set(PIGMENT[1:])
    assert "makes mistakes. Check every question" in lines[key + 1]
    letter = next(choice[0] for choice in choices if choice.endswith("Chlorophyll"))
    assert lines[key + 2] == f"1. {letter}: Chlorophyll (slides 1 to 4)"
    assert "Homework" not in quizzes.model.asked[0].text  # and not what is about the work in class
    with zipfile.ZipFile(path) as archive:
        content, styles = (archive.read(f"{n}.xml").decode() for n in ("content", "styles"))
    assert f'text:style-name="{document.NEW_PAGE}" text:outline-level="2">Answer key' in content
    assert 'fo:break-before="page"' in styles


def test_a_question_that_the_model_cannot_answer_itself_is_left_out(make, documents):
    quizzes = make(written(WRONG, PIGMENT, GAS))
    quizzes.model.doubts = {WRONG[0]}
    quizzes.do("make", 2)
    assert "with 2 questions is ready" in wait_for(quizzes.errand.news, 5)
    assert quizzes.model.checked == [WRONG[0], PIGMENT[0], GAS[0]]
    assert not any("fish" in line for line in text_of(next(documents.glob("*.odt"))))


def test_what_is_missing_comes_from_single_slides(make):
    again = ("What is the green pigment called?", *PIGMENT[1:])
    quizzes = make(written(PIGMENT), written(again), written(again, GAS))
    quizzes.do("make", 3)
    assert wait_for(quizzes.errand.news, 5) == (
        "Your quiz is ready, but I found only 2 questions that made sense. Check it before you use "
        "it. “Open the quiz” shows it."
    )
    whole, *single = (request.text for request in quizzes.model.asked)
    assert whole.startswith("Photosynthesis\n") and whole.endswith("Sugar and oxygen for everyone")
    assert [text.split("\n")[0] for text in single] == [
        "Photosynthesis",
        "Chlorophyll",
        "What plants make",
    ]


def test_without_any_good_question_there_is_no_quiz(make, documents):
    quizzes = make("I can't do that.")
    quizzes.do("make", None)
    assert wait_for(quizzes.errand.news, 5) == (
        "I couldn't write good questions about these slides."
    )
    assert not list(documents.glob("*"))


def test_it_asks_for_a_form_and_the_words_of_the_grade(make):
    quizzes = make(written(PIGMENT), level="grade 4")
    quizzes.do("make", 1)
    assert wait_for(quizzes.errand.news, 5)
    request = quizzes.model.asked[0]
    assert "Write 3 multiple-choice questions" in request.task  # some more, to choose from
    assert "It is for students in Grade 4, so use words that they know." in request.task
    assert request.grammar.startswith("root ::= question{3}\n")


@pytest.mark.parametrize(
    ("abilities", "slides", "count", "reason"),
    [
        ({"can_think": lambda: False}, PLANTS, 5, "I need the AI model for that"),
        ({"will_think": lambda: True}, PLANTS, 5, "still getting ready"),
        ({}, PLANTS, 0, "I can write 1 to 30 questions"),
        ({}, PLANTS, 31, "I can write 1 to 30 questions"),
        ({}, [], 5, "too little text"),
        ({}, [(1, SlideText("Plants", "Plants"))], 5, "too little text"),
        ({}, PLANTS[-1:], 5, "too little text"),
        (
            {},
            [(1, SlideText("Pangngalan", "Ito ay ngalan ng tao, bagay, hayop, pook o pangyayari"))],
            5,
            "about slides in English",
        ),
    ],
)
def test_why_it_cannot_write_one(make, abilities, slides, count, reason):
    quizzes = make(slides=slides, **abilities)
    with pytest.raises(ActionError, match=reason):
        quizzes.do("make", 5 if count is None else count)
    assert not quizzes.errand.is_busy


def test_some_filipino_names_are_fine(make):
    text = "Andres Bonifacio founded the Kataas-taasan, Kagalang-galangang Katipunan ng mga Anak "
    text += "ng Bayan in Tondo, Manila, because he and others wanted to be free from Spain."
    assert make(slides=[(1, SlideText("", text))]).do("make", 1).startswith("I'm writing")


def test_one_quiz_after_the_other(make):
    quizzes = make(written(PIGMENT, GAS))
    quizzes.model.may_go_on.clear()
    quizzes.do("make", 2)
    assert quizzes.errand.is_busy and quizzes.errand.news() == ""
    with pytest.raises(ActionError, match="still writing the last quiz"):
        quizzes.do("make", 2)
    quizzes.model.may_go_on.set()
    assert wait_for(quizzes.errand.news, 5)
    assert not quizzes.errand.is_busy and quizzes.errand.news() == ""


def test_opening_the_last_quiz(make, documents, monkeypatch):
    opened = []
    monkeypatch.setattr(quiz, "desktop_open", opened.append)
    quizzes = make(written(PIGMENT))
    with pytest.raises(ActionError, match="There is no quiz yet"):
        quizzes.do("open", None)
    quizzes.do("make", 1)
    assert wait_for(quizzes.errand.news, 5)
    quizzes.do("open", None)
    assert opened == [str(path) for path in documents.glob("*.odt")]


def test_a_full_disk_is_explained(make, monkeypatch):
    def fail(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr(quiz, "write_document", fail)
    quizzes = make(written(PIGMENT))
    quizzes.do("make", 1)
    assert wait_for(quizzes.errand.news, 5) == "I couldn't save the quiz. Is the disk full?"


def test_a_mistake_in_the_background_is_not_kept_quiet(make, monkeypatch):
    quizzes = make(written(PIGMENT))
    monkeypatch.setattr(quizzes, "_write", lambda *_: 1 / 0)
    quizzes.do("make", 1)
    assert wait_for(quizzes.errand.news, 5) == "Something went wrong while I was writing."


# --- What the model writes -------------------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        ("Which is NOT a planet?", "Pluto", "Mars", "Venus", "Earth"),
        ("Which isn't a planet?", "Pluto", "Mars", "Venus", "Earth"),
        ("What is the main idea of the text?", "Plants", "Dogs", "Cats", "Birds"),
        ("Which plants are mentioned in the text?", "Roses", "Palms", "Ferns", "Trees"),
        ("Who led it?", "Bonifacio", "Bonifacio and Jacinto", "Jacinto", "Rizal"),
        ("Who led it?", "Bonifacio", "bonifacio.", "Jacinto", "Rizal"),
        ("Who led it?", "Bonifacio", "Jacinto", "Jacinto", "Rizal"),
        ("Who led it?", "All of the above", "Bonifacio", "Jacinto", "Rizal"),
        ("Who led it?", "Bonifacio", "Jacinto", "Rizal", "x" * 300),
    ],
)
def test_bad_questions(question):
    assert read_questions(written(question), dice()) == []


@pytest.mark.parametrize(
    ("written_text", "text"),
    [
        ("According to the text, what is 1/2 + 1/3?", "What is 1/2 + 1/3?"),
        ("What is 1/2 + 1/3 according to the slides?", "What is 1/2 + 1/3?"),
        ("What is 1/2 + 1/3, as stated in the text?", "What is 1/2 + 1/3?"),
        ("What is the sum mentioned on this slide?", "What is the sum?"),
        ("What is on the glass slide?", "What is on the glass slide?"),
    ],
)
def test_the_slides_are_not_mentioned(written_text, text):
    sums = "5/6", "2/5", "-5/6", "1/6"
    (question,) = read_questions(written((written_text, *sums)), dice())
    assert question.text == text
    assert question.choices[question.right] == "5/6" and set(question.choices) == set(sums)


def test_a_question_that_was_cut_off_is_ignored():
    text = written(PIGMENT, GAS)
    assert len(read_questions(text, dice())) == 2
    assert len(read_questions(text.rpartition("\n")[0], dice())) == 1


def test_the_right_answer_can_be_anywhere():
    same = dice()
    places = {read_questions(written(PIGMENT), same)[0].letter for _ in range(50)}
    assert places == set("ABCD")


def test_long_slides_are_divided_and_short_ones_are_not():
    long = [(number, "x" * 200) for number in range(1, 11)]
    assert [part.place for part in parts_of(long, 5)] == [
        "slides 1 to 2",
        "slides 3 to 4",
        "slides 5 to 6",
        "slides 7 to 8",
        "slides 9 to 10",
    ]
    assert [len(part.slides) for part in parts_of(long, 1)] == [10]
    assert len(parts_of([(1, "short"), (2, "slides")], 5)) == 1
    assert len(parts_of([(1, "x" * 5000), (2, "short")], 5)) == 1
    assert Part([(3, "one")]).place == "slide 3"


def test_page_numbers_and_the_work_in_class_are_left_out():
    slides = {
        "Seatwork 1\nAnswer the questions": "",
        "Learning Objectives:\nName the parts": "",
        "Plants\nRead page 45 to 47\nThey need light": "Plants\nThey need light",
        "Physical Activity\nIt keeps you healthy": "Physical Activity\nIt keeps you healthy",
    }
    for text, topic in slides.items():
        assert quiz._topic(SlideText("", text)) == topic


# --- By voice ---------------------------------------------------------------------------------


def test_a_quiz_by_voice(teacher, documents, monkeypatch):
    opened, model = [], FakeModel(written(PIGMENT, GAS))
    monkeypatch.setattr(quiz, "desktop_open", opened.append)
    teacher.impress.presentation = lambda: PLANTS
    abilities = teacher.assistant.runner.abilities
    teacher.say("Ana, make a two item quiz.")
    assert teacher.speaker.said[-1].startswith("I need the AI model for that.")
    abilities.think, abilities.can_think = model, lambda: True
    model.may_go_on.clear()
    teacher.say("Ana, make a two item quiz.")
    assert teacher.speaker.said[-1].startswith("I'm writing a quiz with 2 questions.")
    assert teacher.assistant.runner.is_writing  # so the AI model stays, even if it is asleep
    model.may_go_on.set()
    assert wait_for(lambda: teacher.assistant._remind(), 5)
    assert teacher.speaker.said[-1].startswith("Your quiz with 2 questions is ready.")
    assert not teacher.assistant.runner.is_writing
    teacher.say("Ana, open the quiz.")
    assert opened


@pytest.mark.parametrize("text", ["Ana, open the quiz.", "Ana, make a quiz with 5 questions."])
def test_students_cannot_see_the_answers(teacher, database, documents, monkeypatch, text):
    opened = []
    monkeypatch.setattr(quiz, "desktop_open", opened.append)
    teacher.impress.presentation = lambda: PLANTS
    documents.mkdir()
    (documents / "Quiz.odt").touch()
    teacher.say(text, by="Jonah")  # He only helps with the slides.
    assert "Jonah" in teacher.speaker.said[-1] and not opened
    said = teacher.assistant.handle(text, voice="").message  # Somebody without a saved voice.
    assert said and not opened and not teacher.assistant.runner.is_writing
