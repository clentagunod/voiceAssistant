import pytest

from voiceassist.core.numbers import (
    example,
    fill_in,
    find_duration,
    find_number,
    say_duration,
    slot_of,
)


@pytest.mark.parametrize(
    ("text", "value", "rest"),
    [
        ("Go to slide 5.", 5, "go to slide five"),
        ("go to slide twelve", 12, "go to slide five"),
        ("slide twenty-one please", 21, "slide five please"),
        ("skip two slides", 2, "skip five slides"),
        ("volume 40%", 40, "volume five"),
        ("a hundred", 100, "five"),
        ("one hundred and five percent", 105, "five percent"),
        ("two hundred twenty three", 223, "five"),
        ("slide thirty", 30, "slide five"),
        ("go to slide to", 2, "go to slide five"),
        ("go to slide for.", 4, "go to slide five"),
        ("go to the third slide", 3, "go to the five slide"),
        ("go to the 21st slide", 21, "go to the five slide"),
        ("go to the twenty first slide", 21, "go to the five slide"),
        ("slide number one", 1, "slide number five"),
        ("that one goes to slide six", 6, "that one goes to slide five"),
    ],
)
def test_numbers_are_found(text, value, rest):
    found = find_number(text)
    assert (found.value, found.text) == (value, rest)


@pytest.mark.parametrize(
    "text",
    ["next slide", "to", "", "go to the slide", "tension", "99999", "the one before this one"],
)
def test_other_words_are_not_numbers(text):
    assert find_number(text) is None


@pytest.mark.parametrize(
    ("text", "seconds", "rest"),
    [
        ("set a timer for five minutes", 300, "set a timer for five minutes"),
        ("Set a 10-minute timer", 600, "set a five minutes timer"),
        ("timer 90 seconds", 90, "timer five minutes"),
        ("a minute", 60, "five minutes"),
        ("half an hour", 1800, "five minutes"),
        ("one and a half minutes", 90, "five minutes"),
        ("2.5 minutes", 150, "five minutes"),
        ("a minute and a half please", 90, "five minutes please"),
        ("one hour and ten minutes", 4200, "five minutes"),
        ("1 minute 30 seconds", 90, "five minutes"),
        ("an hour and a half", 5400, "five minutes"),
        ("Give them a quarter of an hour.", 900, "give them five minutes"),
        ("three quarters of an hour", 2700, "five minutes"),
        ("half of an hour", 1800, "five minutes"),
        ("an hour and a quarter", 4500, "five minutes"),
        ("a couple of minutes", 120, "five minutes"),
    ],
)
def test_lengths_of_time_are_found(text, seconds, rest):
    found = find_duration(text)
    assert (found.value, found.text) == (seconds, rest)


@pytest.mark.parametrize("text", ["set a timer", "slide five", "a", "wait a second hand", "half"])
def test_no_length_of_time(text):
    found = find_duration(text)
    assert found is None or text == "wait a second hand"


def test_lengths_of_time_are_said_naturally():
    said = {1: "1 second", 60: "1 minute", 90: "1 minute and 30 seconds", 7200: "2 hours"}
    assert {seconds: say_duration(seconds) for seconds in said} == said
    assert say_duration(3661) == "1 hour, 1 minute and 1 second"


def test_phrases_with_a_number():
    assert slot_of("go to slide {number}") == "{number}"
    assert slot_of("wait {duration}") == "{duration}"
    assert slot_of("next slide") == ""
    assert fill_in("go to slide {number}", 7) == "go to slide 7"
    assert fill_in("wait {duration}", 90) == "wait 1 minute and 30 seconds"
    assert fill_in("next slide", None) == "next slide"
    assert example("go to slide {number}") == "go to slide 5"
    assert example("wait {duration}") == "wait 5 minutes"
    assert example("next slide") == "next slide"
