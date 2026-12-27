"""Letters that are spelled out, the way speech recognition writes them down."""

import pytest

from voiceassist.core.spelling import say_letters, spell


@pytest.mark.parametrize(
    ("heard", "text"),
    [
        ("Capital A, B as in boy, 3.", "Ab3"),
        ("A. B. C.", "abc"),
        ("ABC", "abc"),
        ("OK", "ok"),
        ("Small letter b, capital letter C", "bC"),
        ("capital letters A B C, small d", "ABCd"),
        ("the letter A, the number 5", "a5"),
        ("Bravo, X-ray, zulu", "bxz"),
        ("Tano. Hilo.", "tk"),  # tango and kilo, misheard
        ("Double U, double s, triple eight", "wss888"),
        ("twenty three, zero, 45", "23045"),
        ("at sign, dot, underscore, exclamation point", "@._!"),
        ("$, #", "$#"),
        ("?!..", "?!"),
        (".", "."),
        ("space", " "),
        ("capital P, enter", "P\n"),
        ("a, next field, b", "a\tb"),
    ],
)
def test_what_was_spelled(heard, text):
    assert spell(heard) == text


@pytest.mark.parametrize(
    ("heard", "letter"),
    [
        ("B as in the boy", "b"),
        ("B for boy", "b"),
        ("P as in boy.", "b"),  # the word is clearer than the letter
        ("He is an egg.", "e"),
        ("U is an umbrella.", "u"),
        ("Ours in rain.", "r"),
        ("As in apple.", "a"),
        ("T as in tea", "t"),
        ("B for Bravo", "b"),
    ],
)
def test_an_example_word_decides(heard, letter):
    assert spell(heard) == letter


def test_for_is_a_number_between_letters():
    assert spell("A for B") == "a4b"
    assert spell("capital A for capital B") == "A4B"


@pytest.mark.parametrize(
    "heard",
    ["Hello everyone.", "A quick question", "The YO.", "Juan", "ZMA-3", "", "dot com"],
)
def test_anything_else_is_refused_as_a_whole(heard):
    assert spell(heard) is None


def test_reading_it_back():
    assert say_letters("Ab3.@ \n") == "capital A, B, 3, dot, at sign, space, enter"
