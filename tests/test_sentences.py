"""Phrases with free text in them, on the whole list of what the computer can do."""

import pytest

from voiceassist.actions.computer_list import computer_commands
from voiceassist.core.commands import Command
from voiceassist.core.sentences import Sentences


@pytest.fixture(scope="module")
def sentences():
    listed = computer_commands().items()
    return Sentences(Command([*c.phrases], "computer.run", target) for target, c in listed)


@pytest.mark.parametrize(
    ("said", "target", "text"),
    [
        ("Search Google for photosynthesis.", "search https://www.google.com/", "photosynthesis"),
        ("Please search for cats on YouTube", "search https://www.youtube.com/", "cats"),
        ("Find cats on you tube", "search https://www.youtube.com/", "cats"),
        ("Search Google Maps for Manila", "search https://www.google.com/maps/", "Manila"),
        ("Search for pictures of cats", "search https://www.google.com/search?udm=2", "cats"),
        ("Search for my files about plants", "find", "about plants"),
        ("Lookup photosynthesis", "search https://www.google.com/", "photosynthesis"),
        ("Login to Gmail", "login both", "Gmail"),
        ("Type my username for the school portal", "login user", "the school portal"),
        ("Type in my password for Gmail", "login password", "Gmail"),
        ("Poi for team B", "score 1", "team B"),  # as speech recognition may write it
        ("3 points for team B", "score 3", "team B"),
        ("Three points for team B", "score 3", "team B"),
        ("Give team B5 points", "score 5", "team B"),
        ("Switch to the class 7B", "class use", "7B"),
    ],
)
def test_the_phrase_that_fits_best_wins(sentences, said, target, text):
    found = sentences.find(said)
    assert found.command.target.startswith(target) and found.text == text


@pytest.mark.parametrize(
    "said",
    [
        "Behind this mask he had placed all that he could have thought",  # sounds like "point to"
        "Paint this box red",
        "6 points for team A",  # is on no list, and must not become 5
        "Not today",  # sounds like "note"
    ],
)
def test_what_only_sounds_alike_is_something_else(sentences, said):
    assert sentences.find(said) is None
