"""Phrases with free text in them, on the whole list of what the computer can do."""

import pytest

from voiceassist.actions.computer_list import computer_commands
from voiceassist.core.commands import Command
from voiceassist.core.sentences import Sentences


@pytest.fixture(scope="module")
def sentences():
    listed = computer_commands().items()
    phrases = ((target, [*c.phrases, *c.casual]) for target, c in listed)
    return Sentences(Command(said, "computer.run", target) for target, said in phrases)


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
        ("Point at the map", "click hover", "the map"),  # is no point for a team
        ("Were is my file about plants", "find", "about plants"),
        ("Where's my file about plants", "find", "about plants"),
        ("Watt is water in French", "search https://translate.google.com/?sl=auto&tl=fr", "water"),
        ("Cats on YouTube", "search https://www.youtube.com/", "Cats"),  # begins with the text
        ("Ben Cruz is absent", "attendance absent", "Ben Cruz"),
        ("Type everybody is absent", "type text", "everybody is absent"),
        ("Number 4 is absent", "attendance absent", "4"),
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
        "Point it up to the sky",  # is no point for a team
        "There is an old story about this",  # sounds like "where is"
        "There's a cat on the roof",
        "That is written in French",  # sounds like "what is"
        "That does not mean",
        "Print the worksheet",  # looks and sounds like "point to"
        "Print the exam for my class",
    ],
)
def test_what_only_sounds_alike_is_something_else(sentences, said):
    assert sentences.find(said) is None


@pytest.mark.parametrize(
    "said", ["give them – –", "could you – give", "– – –", "give … – …", "- -"]
)
def test_signs_without_words_are_no_sentence(said):
    """Speech recognition writes them now and then. They once stopped the assistant."""
    phrases = ["give {text} a point", "point for {text}", "take a point from {text}"]
    assert Sentences([Command(phrases, "computer.run", "score 1 {text}")]).find(said) is None
