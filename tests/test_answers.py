"""Sums must be exact, and nothing but a sum may ever be worked out."""

from datetime import datetime

import pytest

from voiceassist.actions.answers import Answers, is_question, work_out
from voiceassist.actions.errors import ActionError


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("What is 15 percent of 240?", "36"),
        ("What's 15% of 240?", "36"),
        ("what is fifteen percent of two hundred forty", "36"),
        ("How much is 12 times 8?", "96"),
        ("calculate 7 plus 3 times 2", "13"),
        ("What is 1,250 divided by 5?", "250"),
        ("what is 10 divided by 4", "2.5"),
        ("what is 10 divided by 3", "about 3.33"),
        ("What is the square root of 144?", "12"),
        ("what is 7 squared", "49"),
        ("what is 2 to the power of 10", "1,024"),
        ("what is half of 90", "45"),
        ("what is three quarters of 200", "150"),
        ("Please, what is twenty-five minus nine?", "16"),
        ("what is 200 plus 10 percent", "220"),
        ("what is 20 percent off 50", "40"),
        ("what is 2.5 times 4", "10"),
        ("what is two point five times four", "10"),
        ("What is 3 thousand times 2?", "6,000"),
        ("what is two thousand five hundred plus 1", "2,501"),
        ("What is 6 x 7?", "42"),
        ("What is 6 × 7?", "42"),
        ("what is 3 minus 8", "-5"),
        ("12*(3+4)", "84"),
        ("what is 0.1 plus 0.2", "0.3"),
    ],
)
def test_sums(said, answer):
    assert work_out(said) == f"That is {answer}."


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("How do you spell necessary?", "necessary: N, E, C, E, S, S, A, R, Y."),
        ("how would you spell the word cat", "cat: C, A, T."),
    ],
)
def test_spelling_a_word(said, answer):
    assert work_out(said) == answer


@pytest.fixture
def make():
    """Returns a function that makes them with these settings."""

    def make(
        think, will_think=lambda: False, length="short", level="anyone", instructions="", context=""
    ):
        values = {
            "length": length,
            "level": level,
            "instructions": instructions,
            "context": context,
        }
        return Answers(think, will_think, lambda key: values[key.removeprefix("answers.")])

    return make


def test_other_questions_go_to_the_ai_model(make):
    asked = []

    def think(task, text, _tokens):
        asked.append(text)
        return {"Why is the sky blue?": "Because light\nscatters.", "Who am I?": "I don’t know."}[
            text
        ]

    answers = make(think)
    said = answers.answer("Why is the sky blue?")
    assert said == "The AI model thinks: Because light scatters."
    with pytest.raises(ActionError, match="search Google for"):
        answers.answer("Who am I?")
    assert answers.answer("What is 2 plus 2?") == "That is 4."
    assert len(asked) == 2


def test_context_guides_the_first_answer_and_the_rewrite(make):
    asked = []
    context = "You are my coach.\nOur team is called the Falcons."
    answers = make(lambda *task: asked.append(task) or "Falcons.", context=context)
    question = "What is our team called?"
    answers.answer(question, is_short=False)
    assert len(asked) == 2
    for task, text, _ in asked:
        assert task.count(context) == 1
        assert question in text and context not in text
    assert "I don't know" in asked[0][0] and "Keep to these facts" in asked[1][0]


@pytest.mark.parametrize(
    ("settings", "is_short", "wanted", "tokens"),
    [
        ({}, False, ["in four to six sentences"], 200),
        ({"level": "grade 7"}, True, ["one or two short", "for students in Grade 7, so"], 90),
        (
            {"level": "grade 7", "instructions": "end with a question."},
            False,
            ["four to six", "Grade 7", "The teacher also wants this: end with a question. Keep"],
            200,
        ),
    ],
)
def test_an_answer_is_written_again_as_the_teacher_wants_it(
    make, settings, is_short, wanted, tokens
):
    asked = []

    def think(*task):
        asked.append(task)
        return "Light scatters." if len(asked) == 1 else "It is the light.\nIt scatters."

    said = make(think, **settings).answer("Why is the sky blue?", is_short)
    assert said == "The AI model thinks: It is the light. It scatters."
    (first, question, _), (task, text, room) = asked
    assert question == "Why is the sky blue?" and "answer exactly: I don't know." in first
    assert text == "Question: Why is the sky blue?\nShort answer: Light scatters."
    assert all(part in task for part in wanted) and room == tokens


def test_wishes_never_make_it_invent_an_answer(make):
    asked = []
    answers = make(lambda *task: asked.append(task) or "I don't know.", level="grade 7")
    with pytest.raises(ActionError, match="search Google for"):
        answers.answer("What did I teach yesterday?", is_short=False)
    assert len(asked) == 1  # Only the plain question was asked, and nothing was made of it.


def test_the_short_answer_is_enough_if_the_model_stops_after_it(make):
    replies = ["Light scatters.", ""]
    answers = make(lambda *_: replies.pop(0), level="grade 7")
    assert answers.answer("Why is the sky blue?") == "The AI model thinks: Light scatters."


def test_a_model_that_is_not_ready_yet_is_no_reason_to_ask_google(make):
    answers = make(lambda *_: "", will_think=lambda: True)
    with pytest.raises(ActionError, match="still getting ready"):
        answers.answer("Why is the sky blue?")
    assert answers.answer("What is 2 plus 2?") == "That is 4."


@pytest.mark.parametrize(
    ("said", "is_it"),
    [
        ("Why is the sky blue?", True),
        ("Please could you explain gravity to a child", True),
        ("What's a noun?", True),
        ("how come", False),
        ("Blue is the sky", False),
        ("", False),
    ],
)
def test_what_counts_as_a_question(said, is_it):
    assert is_question(said) == is_it


def test_dividing_by_zero():
    assert work_out("what is 5 divided by 0") == "Nothing can be divided by zero."


@pytest.mark.parametrize(
    "said",
    [
        "What is photosynthesis?",
        "What is 5?",
        "what is on slide 5",
        "Go to slide 5",
        "volume 40 percent",
        "what time is it",
        "__import__('os').system('ls')",
        "9**9**9**9",
        "what is 10 to the power of 1000",
        "what is the square root of a tree",
        "how much time is left",
        "sqrt",
        "((((",
        "1" * 100 + "+1",
        "",
    ],
)
def test_everything_else_is_not_a_sum(said):
    assert work_out(said) == ""


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("How many days until June 5?", "That is in 159 days."),
        ("how many days are left until January 1st", "That is in 4 days."),
        ("how many days until tomorrow", "That is tomorrow."),
        ("how many days until the holidays", ""),
    ],
)
def test_counting_days(said, answer):
    assert work_out(said, datetime(2026, 12, 28, 10, 0)) == answer
