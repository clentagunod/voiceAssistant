"""What a teacher says about students by number. Most sentences here are how speech recognition
really wrote them down, spoken by seven voices."""

import pytest

from voiceassist.actions.by_number import (
    ABSENT,
    HERE,
    LATE,
    read_marks,
    read_number,
    read_scores,
)
from voiceassist.actions.errors import ActionError

ALL = {ABSENT, LATE}


@pytest.mark.parametrize(
    ("said", "students", "cleared"),
    [
        ("Numbers 4 and 12 are absent.", {4: ABSENT, 12: ABSENT}, set()),
        ("Lumbers 4 and 12 are absent.", {4: ABSENT, 12: ABSENT}, set()),
        ("Numbers to 15 and 31 are absent.", {2: ABSENT, 15: ABSENT, 31: ABSENT}, set()),
        ("No. 4 is absent", {4: ABSENT}, set()),
        ("number twenty one is absent", {21: ABSENT}, set()),
        ("2. Absinthe", {2: ABSENT}, set()),
        ("Absent are 4 and 12", {4: ABSENT, 12: ABSENT}, set()),
        ("4 and 12", {4: ABSENT, 12: ABSENT}, set()),
        ("Number 12 is not here.", {12: ABSENT}, set()),
        ("Number seven is late.", {7: LATE}, set()),
        ("Lamba 7 is late.", {7: LATE}, set()),
        ("Number 7 is light", {7: LATE}, set()),
        ("number 4 came late", {4: LATE}, set()),
        ("Number four is here.", {4: HERE}, set()),
        ("Number 4 just came", {4: HERE}, set()),
        ("Number 4 is not absent", {4: HERE}, set()),
        ("Number 14 is absent and number 40 is late.", {14: ABSENT, 40: LATE}, set()),
        ("Everyone is here.", {}, ALL),
        ("Nobody is absent.", {}, {ABSENT}),
        ("No one is late", {}, {LATE}),
        ("Everyone is here except number 9.", {9: ABSENT}, ALL),
        ("All but 4 and 12 are here", {4: ABSENT, 12: ABSENT}, ALL),
        ("Everyone is here except number 9, who is late", {9: LATE}, ALL),
        ("Nobody is absent except 4", {4: ABSENT}, {ABSENT}),
        ("Everyone's here.", {}, ALL),
        ("They're all here.", {}, ALL),
        ("We are all here.", {}, ALL),
        ("No one's absent.", {}, {ABSENT}),
        ("Complete.", {}, ALL),
        ("The class is complete.", {}, ALL),
        ("Perfect attendance!", {}, ALL),
        ("Number 12 came in.", {12: HERE}, set()),
        ("Number 12 came in late.", {12: LATE}, set()),
        # These change nothing for the others who were named before.
        ("Everyone else is here.", {}, set()),
        ("The rest is here.", {}, set()),
        ("Nobody else.", {}, set()),
        ("No one else is absent.", {}, set()),
        ("Number 4 is absent, everyone else is here.", {4: ABSENT}, set()),
        ("4 and 12 are absent. The rest are here.", {4: ABSENT, 12: ABSENT}, set()),
    ],
)
def test_the_attendance_is_understood(said, students, cleared):
    marks = read_marks(said)
    assert (marks.students, marks.cleared) == (students, cleared)


@pytest.mark.parametrize(
    "said",
    [
        "",
        "Good morning class",
        "Maria, please sit down",
        "Open your books on page 45",
        "Is number 5 here?",
        "Who is absent?",
        "You are late",
        "Everyone is absent",
        "We have 5 minutes left",
        "There are 30 students here",
        "Perfect!",
        "Your project is complete",
        "The others are late",
    ],
)
def test_what_is_said_to_the_class_marks_nobody(said):
    assert read_marks(said) is None


@pytest.mark.parametrize(
    "said", ["Ben Cruz is absent.", "Maria is late", "Ben and Carla are absent"]
)
def test_names_are_not_taken(said):
    with pytest.raises(ActionError, match="Say the numbers, such as “number 4 is absent”"):
        read_marks(said)


@pytest.mark.parametrize(
    "said", ["Number 31.5 is late", "Number 7 is Lake", "Numbers 4 and 12 are Atsun"]
)
def test_unclear_words_about_a_number_are_asked_again(said):
    with pytest.raises(ActionError, match="say that again"):
        read_marks(said)


def scores(said, highest=20, waiting=False):
    """In a class of 35."""
    found = read_scores(said, 35, highest, waiting)
    return found and found.pairs


@pytest.mark.parametrize(
    ("said", "pairs"),
    [
        ("Number 12 has 18.", [(12, 18)]),
        ("12 as 18", [(12, 18)]),
        ("Number 7 is 15.", [(7, 15)]),
        ("4. HES 20", [(4, 20)]),
        ("number 2S5", [(2, 5)]),
        ("No. 8S0", [(8, 0)]),
        ("Number 31 has nine and a half.", [(31, 9.5)]),
        ("31. 9.5 points", [(31, 9.5)]),
        ("number 12 got 18 points", [(12, 18)]),
        ("Number 12, 18 points.", [(12, 18)]),
        ("12. 18 points", [(12, 18)]),
        ("Number two, five points.", [(2, 5)]),
        ("12-18", [(12, 18)]),
        ("14.14 points", [(14, 14)]),  # joined, but there is no student 14.14
        ("8.0 points", [(8, 0)]),
        ("1218", [(12, 18)]),  # 1 has no 218, and there is no student 121
        ("Student 2817", [(28, 17)]),
        ("1,218 points", [(12, 18)]),
        ("number 12 has 18 number 13 has 20", [(12, 18), (13, 20)]),
        ("12 18 13 20", [(12, 18), (13, 20)]),
        ("18 points for number 12", [(12, 18)]),
        ("Number 12 has 18 out of 20", [(12, 18)]),
        ("Number 12 has 15, not 18.", [(12, 15)]),
        ("No, number 12 has 15.", [(12, 15)]),
        ("Change number 12 to 15.", [(12, 15)]),
        ("Give 15 to number 12.", [(12, 15)]),
        ("Number 12 has a perfect score.", [(12, 20)]),
        ("Number 12, perfect.", [(12, 20)]),
        ("A perfect score for number 12.", [(12, 20)]),
        ("Number 12 has no points", [(12, 0)]),
        ("Number 12 got zero", [(12, 0)]),
        ("Number 12 has no score.", [(12, None)]),
        ("Number 12 is absent.", [(12, None)]),
        ("Numbers 13 and 14 have 15.", [(13, 15), (14, 15)]),
        ("Numbers 13, 14 and 20 got 15 points.", [(13, 15), (14, 15), (20, 15)]),
        ("13 and 14 both have 15", [(13, 15), (14, 15)]),
        ("Numbers 13 and 14 are 15.", [(13, 15), (14, 15)]),
        ("Numbers 13 and 14 half 15", [(13, 15), (14, 15)]),
        ("8. Has no score", [(8, None)]),
        ("Number 13 has 15, and 14 has 16.", [(13, 15), (14, 16)]),
    ],
)
def test_scores_are_understood(said, pairs):
    assert scores(said) == pairs


@pytest.mark.parametrize(
    "said",
    [
        "number 25 points",  # 20 and 5, or 2 and 5
        "18 points",
        "12. Aching Points",
        "Number 20 has fire.",
        "18 13 20",
        "31.5 has 9.5",
        "Numbers 13 and 14 have 15 and 16.",
        "Number 13 and 14 has 15.",
        "He got 18.",  # but nobody knows who
        "Ben has 18.",
    ],
)
def test_scores_that_could_mean_something_else_are_asked_again(said):
    with pytest.raises(ActionError, match="say that again"):
        scores(said)


def test_joined_numbers_need_a_known_maximum():
    with pytest.raises(ActionError, match="say that again"):
        scores("1218", highest=0)  # 1 and 218 would be possible, too.


@pytest.mark.parametrize(
    "said",
    [
        "Good morning",
        "Open your books on page 12",
        "You have 5 minutes",
        "Sit down please",
        "Perfect!",
        "Who is absent?",
        "What is number 12?",
    ],
)
def test_what_is_said_to_the_class_is_no_score(said):
    assert scores(said) is None


def test_the_points_may_follow_after_a_pause():
    assert read_scores("Number 12.", 35, 20, False).student == 12
    assert scores("18 points", waiting=True) == scores("18", waiting=True) == [(0, 18)]
    assert scores("18.5", waiting=True) == [(0, 18.5)]
    assert scores("She got 18 out of 20", waiting=True) == scores("It's 18", waiting=True)
    assert scores("Perfect!", waiting=True) == [(0, 20)]
    assert read_scores("Number 12 has", 35, 20, False).student == 12
    assert read_scores("Number 13", 35, 20, True).student == 13  # another one after all
    assert read_scores("Number 45", 35, 20, False).student == 45  # who does not exist


@pytest.mark.parametrize(
    ("said", "number"),
    [
        ("20", 20),
        ("Out of 20.", 20),
        ("twenty five points", 25),
        ("It is out of fifty", 50),
        ("It's out of 20", 20),
        ("20 items", 20),
        ("There are 20 items.", 20),
        ("The perfect score is 20", 20),
        ("Number 12 has 18", None),
        ("I don't know", None),
    ],
)
def test_the_highest_score_is_one_number(said, number):
    assert read_number(said) == number
    if number and said.lower().startswith("out of"):
        assert read_scores(said, 35, 0, False).highest == number
