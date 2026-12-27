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


def test_other_questions_go_to_the_ai_model():
    asked = []

    def think(task, text, _tokens):
        asked.append(text)
        return {"Why is the sky blue?": "Because light\nscatters.", "Who am I?": "I don’t know."}[
            text
        ]

    answers = Answers(think)
    said = answers.answer("Why is the sky blue?")
    assert said == "The AI model thinks: Because light scatters."
    with pytest.raises(ActionError, match="search Google for"):
        answers.answer("Who am I?")
    assert answers.answer("What is 2 plus 2?") == "That is 4."
    assert len(asked) == 2


def test_a_model_that_is_not_ready_yet_is_no_reason_to_ask_google():
    answers = Answers(lambda *_: "", will_think=lambda: True)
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
