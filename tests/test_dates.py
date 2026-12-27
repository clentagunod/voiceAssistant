"""When something should happen, the way people say it."""

from datetime import datetime, timedelta

import pytest

from voiceassist.core.dates import EVERY_DAY, SCHOOL_DAYS, When, find_when, next_time, say_when

NOW = datetime(2026, 12, 28, 10, 0)  # a Monday
SOON = {"in 20 minutes": 20, "in half an hour": 30, "in an hour": 60, "in two hours": 120}


@pytest.mark.parametrize(
    ("said", "at", "rest"),
    [
        ("at 3 PM to submit the grades", (28, 15, 0), "submit the grades"),
        ("to submit the grades at 3 p.m.", (28, 15, 0), "submit the grades"),
        ("to submit the grades at 3:30 pm.", (28, 15, 30), "submit the grades"),
        ("at 3 to call Ben's mother", (28, 15, 0), "call Ben's mother"),
        ("at 11 to print the test", (28, 11, 0), "print the test"),
        ("at 9 to print the test", (28, 21, 0), "print the test"),  # 9 in the morning is over
        ("at 9 AM to print the test", (29, 9, 0), "print the test"),
        ("tomorrow at 7 to bring chalk", (29, 7, 0), "bring chalk"),
        ("tomorrow at 7.45 to bring chalk", (29, 7, 45), "bring chalk"),
        ("tomorrow at seven thirty to bring chalk", (29, 7, 30), "bring chalk"),
        ("tomorrow at half past seven to bring chalk", (29, 7, 30), "bring chalk"),
        ("at a quarter to four about the meeting", (28, 15, 45), "the meeting"),
        ("at quarter to four about the meeting", (28, 15, 45), "the meeting"),
        ("at ten past two that I have a visitor", (28, 14, 10), "I have a visitor"),
        ("tomorrow about the meeting", (29, 8, 0), "the meeting"),
        ("tomorrow morning to water the plants", (29, 8, 0), "water the plants"),
        ("tomorrow afternoon at 2 to water the plants", (29, 14, 0), "water the plants"),
        ("this evening to call home", (28, 18, 0), "call home"),
        ("tonight at 8 to call home", (28, 20, 0), "call home"),
        ("at 7 in the evening to call home", (28, 19, 0), "call home"),
        ("on Friday at 1 to return the books", (32, 13, 0), "return the books"),
        ("next Monday to return the books", (35, 8, 0), "return the books"),
        ("on December 30 at noon to eat", (30, 12, 0), "eat"),
        ("on the 30th of December at 12:15 to eat", (30, 12, 15), "eat"),
        ("the day after tomorrow at 5 PM to pack", (30, 17, 0), "pack"),
        ("at midnight to sleep", (29, 0, 0), "sleep"),
        ("at 15:20 to sweep", (28, 15, 20), "sweep"),
        ("at 730 tomorrow to sweep", (29, 7, 30), "sweep"),
        ("at 5 o'clock to buy 3 books", (28, 17, 0), "buy 3 books"),
    ],
)
def test_a_time_and_what_to_do(said, at, rest):
    day, hour, minute = at
    when, left = find_when(said, NOW)
    expected = datetime(2026, 12, 1, hour, minute) + timedelta(days=day - 1)
    assert (when, left) == (When(expected), rest)


@pytest.mark.parametrize("said", SOON)
def test_some_time_from_now(said):
    when, rest = find_when(f"{said} to check the oven", NOW)
    assert (when.at - NOW).total_seconds() == SOON[said] * 60
    assert rest == "check the oven"


@pytest.mark.parametrize(
    ("said", "repeat", "at"),
    [
        ("every weekday at 7 to take the attendance", SCHOOL_DAYS, (29, 7, 0)),
        ("every school day at 7 AM to take the attendance", SCHOOL_DAYS, (29, 7, 0)),
        ("every day at 4 PM to take the attendance", EVERY_DAY, (28, 16, 0)),
        ("every morning to take the attendance", EVERY_DAY, (29, 8, 0)),
        ("every evening at 6:30 to take the attendance", EVERY_DAY, (28, 18, 30)),
        ("every Monday at 8 to take the attendance", "0", (35, 8, 0)),
        ("every Tuesday and Thursday at 1 to take the attendance", "13", (29, 13, 0)),
        ("to take the attendance on Fridays at 7", "4", (32, 7, 0)),
        ("daily at noon to take the attendance", EVERY_DAY, (28, 12, 0)),
    ],
)
def test_again_and_again(said, repeat, at):
    day, hour, minute = at
    when, rest = find_when(said, NOW)
    assert rest == "take the attendance"
    assert when == When(datetime(2026, 12, 1, hour, minute) + timedelta(days=day - 1), repeat)


@pytest.mark.parametrize(
    ("said", "seconds"),
    [("every 30 minutes to drink", 1800), ("every hour to drink", 3600), ("every 2 hours", 7200)],
)
def test_every_so_often(said, seconds):
    when, _ = find_when(said, NOW)
    assert when == When(NOW + timedelta(seconds=seconds), f"+{seconds}")
    late = NOW + timedelta(seconds=2.5 * seconds)
    assert next_time(when, late).at == NOW + timedelta(seconds=3 * seconds)


@pytest.mark.parametrize(
    "said",
    ["to buy 3 books", "to meet Mark at the gate", "today", "", "to read page 7 and 30 more"],
)
def test_without_a_time_there_is_none(said):
    assert find_when(said, NOW)[0] is None


def test_the_next_time_skips_the_weekend():
    friday = datetime(2027, 1, 1, 7, 0)
    assert next_time(When(friday, SCHOOL_DAYS), friday).at == datetime(2027, 1, 4, 7, 0)
    assert next_time(When(friday, "4"), friday).at == datetime(2027, 1, 8, 7, 0)
    later = datetime(2027, 2, 3, 12, 0)  # after a long holiday
    assert next_time(When(friday, SCHOOL_DAYS), later).at == datetime(2027, 2, 4, 7, 0)


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("at 3 pm", "today at 3 PM"),
        ("tomorrow at 7:30", "tomorrow at 7:30 AM"),
        ("on Thursday at 9", "on Thursday at 9 AM"),
        ("on January 25 at 9", "on Monday, January 25, at 9 AM"),
        ("every weekday at 7", "every weekday at 7 AM"),
        ("every Monday and Friday at 7", "every Monday and Friday at 7 AM"),
        ("every hour", "every hour"),
        ("every 90 minutes", "every 1 hour and 30 minutes"),
    ],
)
def test_it_can_say_what_it_understood(said, answer):
    assert say_when(find_when(said, NOW)[0], NOW) == answer


def test_a_date_that_does_not_exist_is_ignored():
    assert find_when("on February 30 to rest", NOW)[0] is None
    assert find_when("on February 29 to rest", NOW)[0].at == datetime(2028, 2, 29, 8, 0)
