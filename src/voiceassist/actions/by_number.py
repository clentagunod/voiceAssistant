"""What a teacher says about students by number: "4 and 12 are absent", "number 12 has 18".

Speech recognition hears numbers well, but likes to join them. "Number 12, 18 points" was written
down as "12.18 points", "Number 1218" and "No. 12S18". What can only mean one thing is accepted, and
the rest has to be said again. Everything else that is said meanwhile is for the class, not for us.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from voiceassist.actions.errors import ActionError
from voiceassist.core.numbers import SOUNDS_LIKE, number_at
from voiceassist.core.text import QUESTION_WORDS, sound_key

ABSENT, LATE, HERE = "absent", "late", "here"
NO_NAMES = "Say the numbers, such as “number 4 is absent”."
Points = int | float

_AGAIN = "Please say that again."
_LIKE_THIS = "Please say that again, like “number 12 has 18”."
_REST = "everyoneelse"  # what stays of "everyone else is here"
_NO_SCORE, _FULL_SCORE = "none", "perfect"
_PART = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+(?:['’][^\W\d_]+)*")

Patterns = Sequence[tuple[re.Pattern[str], str]]


def _patterns(*pairs: tuple[str, str]) -> Patterns:
    return [(re.compile(pattern, re.IGNORECASE), clearer) for pattern, clearer in pairs]


# Other ways to say the same thing, and the odd ways in which it is written down.
_CLEARER = _patterns(
    (r"(?<=\d) ?s ?(?=\d)", " has "),  # "2S5"
    (r"(?<=\d),(?=\d{3}\b)", ""),  # "1,218"
    (r"\bno\.? ?(?=\d)", "number "),
    (r"\b(every ?(?:one|body)|no ?(?:one|body))['’]s\b", r"\1 is"),
    (r"\bno one\b", "nobody"),
    (r"\bevery (?:one|body)\b", "everyone"),
    (r"\b(?:apart from|except for|all but)\b", "except"),
    (r"\b(?:not|isn['’]?t|aren['’]?t) (?:here|present|back|in)\b", ABSENT),
    (r"\b(?:not|isn['’]?t|aren['’]?t) (?:absent|missing|late)\b", HERE),
)
_ABOUT_ATTENDANCE = _patterns(
    (
        r"^(?:(?:everyone|everybody|we|they|(?:the |our )?(?:class|attendance)) (?:is|are) )?"
        r"(?:(?:all )?complete|(?:complete|perfect) attendance)\W*$",
        "everyone is here",
    ),
    (
        r"\b(?:every(?:one|body) else|(?:all )?the others|the rest)"
        r"(?:['’]s| is| are| was| were)? (?:here|present)\b",
        _REST,
    ),
    (r"\bnobody else(?: is| was)?(?: absent| missing| late)?\b", _REST),
)
_ABOUT_SCORES = _patterns(
    (r"\bno (?:score|paper)\b|\b(?:absent|missing|excused|sick)\b", _NO_SCORE),
    (r"\bno points?\b", "0"),
    (r"\b(?:a )?(?:perfect|full)(?: score| marks| points)?\b", _FULL_SCORE),
)

_STATUS = {
    **dict.fromkeys((ABSENT, "missing", "away", "sick", "ill", "excused"), ABSENT),
    **dict.fromkeys((LATE, "tardy"), LATE),
    **dict.fromkeys((HERE, "present", "back", "arrived"), HERE),
}
_SOUNDS = {sound_key(status): status for status in (ABSENT, LATE)}  # "Number 7 is light"
# "Is number 5 here?", "There are 30 students here"
_ASKS = QUESTION_WORDS | {"is", "are", "was", "were", "has", "have", "there"}
_CAME = {"came", "come", "comes"}
_EVERYONE = {"everyone", "everybody", "all"}
_NUMBER = {"number", "numbers", "student", "students"}
_THEY = {"he", "she", "they", "it", "its", "shes", "theyre"}
_AROUND = (
    _NUMBER
    | _THEY
    | {"and", "is", "are", "was", "were", "the", "a", "for", "of", "with", "then", "so", "ok"}
    | {"also", "too", "again", "now", "only", "still", "just", "today", "okay", "please", "yes"}
)
_AROUND_MARKS = _AROUND | _CAME | _EVERYONE | {"we", "has", "in", "mark", "as", "nobody", _REST}
# Also what "has" and "have" are heard as.
_HAS = {"has", "have", "had", "is", "as", "got", "gets", "get", "hes", "scored", "scores", "with"}
_HAS |= {"are", "half", "at"}
_POINTS = {"point", "points", "score", "marks"}
_CHANGES = {"change", "correct", "raise", "make"}  # "Change number 12 to 15"
_AROUND_SCORES = _AROUND | _HAS | _POINTS | _CHANGES
_AROUND_SCORES |= {"both", "all", "should", "be", "to", "give"}
_AROUND_HIGHEST = _AROUND | _HAS | _POINTS | {"there", "out", "highest", "possible", "perfect"}
_AROUND_HIGHEST |= {"total", "item", "items", "question", "questions"}
_JOINED = 3  # So many digits can be two numbers without a doubt.
_MOST_STRANGERS = 1  # A misheard word, such as "Lumbers 4 and 12 are absent".
_LONGEST_NAME = 4  # words
_NOT_A_NAME = _EVERYONE | {"i", "im", "you", "youre", "we", "he", "she", "it", "this", "that"}
_NOT_A_NAME |= {"nobody", "others", "class"}


@dataclass(frozen=True)
class Marks:
    """Who is absent, late or here, by number."""

    students: dict[int, str] = field(default_factory=dict)
    cleared: frozenset[str] = frozenset()  # "Everyone is here" takes these away from all others.


EVERYONE_IS_HERE = Marks(cleared=frozenset({ABSENT, LATE}))


@dataclass(frozen=True)
class Scores:
    pairs: list[tuple[int, Points | None]] = field(default_factory=list)  # None: has no score
    student: int | None = None  # who was named without any points, as they may still follow
    highest: Points | None = None  # what was possible


# --- Attendance -------------------------------------------------------------------------------


def read_marks(text: str) -> Marks | None:
    """None if this was not about the attendance."""
    said = _parts(text, _ABOUT_ATTENDANCE)
    if not said or said[0] in _ASKS:
        return None
    waiting: list[int] = []
    students: dict[int, str] = {}
    found: list[str] = []
    is_except, strangers = False, 0
    for word in said:
        if word[0].isdigit():
            waiting.append(_student(word))
        elif status := _status(word):
            found.append(status)
            if not is_except:
                students.update(dict.fromkeys(waiting, status))
                waiting = []
        elif word == "except":
            is_except = True
        elif word not in _AROUND_MARKS:
            strangers += 1
    if strangers > _MOST_STRANGERS or (strangers and not (found and (waiting or students))):
        if not waiting and not students and _is_about_a_name(said):
            raise ActionError(NO_NAMES)
        if waiting and strangers == 1 and not {"is", "are"}.isdisjoint(said):
            raise ActionError(_AGAIN)  # "Number 7 is Lake"
        return None
    is_nobody = "nobody" in said
    if is_nobody or is_except or not _EVERYONE.isdisjoint(said):
        return _marks_of_all(found, waiting, is_nobody) if not students else None
    # "4 and 12" answers who is absent, and "absent are 4 and 12" says it the other way around.
    otherwise = ABSENT if _CAME.isdisjoint(said) else HERE  # "Number 4 just came"
    students.update(dict.fromkeys(waiting, found[-1] if found else otherwise))
    return Marks(students) if students or _REST in said else None


def _is_about_a_name(said: list[str]) -> bool:
    """Such as "Ben Cruz is absent"."""
    name, end = [word for word in said[:-2] if word not in _NUMBER], said[-2:]
    return (
        1 <= len(name) <= _LONGEST_NAME
        and _NOT_A_NAME.isdisjoint(name)
        and end[0] in ("is", "are")
        and _STATUS.get(end[1]) in (ABSENT, LATE)
    )


def _marks_of_all(found: list[str], but: list[int], is_nobody: bool) -> Marks | None:
    """ "Everyone is here", "nobody is late", or "everyone is here except 4 and 12"."""
    if not found or (found[0] == HERE) == is_nobody:
        return None  # "Everyone is absent"
    cleared = frozenset({found[0]}) if is_nobody else EVERYONE_IS_HERE.cleared
    return Marks(dict.fromkeys(but, LATE if found[-1] == LATE else ABSENT), cleared)


def _status(word: str) -> str:
    return _STATUS.get(word) or ("" if word in _AROUND_MARKS else _SOUNDS.get(sound_key(word), ""))


# --- Scores -----------------------------------------------------------------------------------


def read_scores(text: str, students: int, highest: Points, is_waiting: bool) -> Scores | None:
    """None if this was not about scores.

    There are so many `students` in the class, and `highest` points are possible, or 0 if that is
    not known yet. `is_waiting` says that a student was named and the points are still to come.
    They are for student 0 then.
    """
    said = _parts(text, _ABOUT_SCORES)
    if not said or said[0] in QUESTION_WORDS:
        return None
    most = None
    for at in range(len(said) - 2):
        if said[at : at + 2] == ["out", "of"] and said[at + 2][0].isdigit():
            most = _points(said[at + 2])
            del said[at : at + 3]
            break
    for at in range(len(said) - 1):
        if said[at] == "not" and _is_value(said[at + 1]):  # "Number 12 has 15, not 18"
            del said[at : at + 2]
            break
    values = [word for word in said if _is_value(word)]
    others = {word for word in said if not _is_value(word)}
    strangers = len(others - _AROUND_SCORES)
    has_points = not _POINTS.isdisjoint(others)
    if strangers > _MOST_STRANGERS or (strangers and not (has_points or others & _HAS)):
        return None
    if not values:
        return Scores(highest=most) if most else None
    if strangers and len(values) == 1:
        raise ActionError(_LIKE_THIS)  # "12. Aching points", or "Ben has 18"
    highest = most or highest
    if pairs := _pairs(said, values):
        found = [(_student(who), _points(what, highest)) for who, what in pairs]
        return Scores(found, highest=most)
    [value] = values
    is_named = not _NUMBER.isdisjoint(others)
    if is_waiting and not is_named:
        return Scores([(0, _points(value, highest))], highest=most)
    if not value[0].isdigit():
        return None  # "Perfect!"
    if value.isdecimal() and not has_points and (is_named or others.isdisjoint(_HAS | _THEY)):
        who = int(value)
        # "Number 45" is none of 35 students, but was clearly meant to be one.
        if who <= students or (is_named and len(value) < _JOINED):
            return Scores(student=who, highest=most)
    fitting = [
        (who, what)
        for who, what in _splits(value)
        if 1 <= who <= students and (not highest or what <= highest)
    ]
    # "25 points" may be 20 and 5, or 2 and 5. "1218" can only be 12 and 18.
    if len(fitting) != 1 or len(value) < _JOINED:
        raise ActionError(_LIKE_THIS)
    return Scores(fitting, highest=most)


def _pairs(said: list[str], values: list[str]) -> list[tuple[str, str]]:
    """Students and their points, or nothing if there is only one number."""
    verb = next((at for at, word in enumerate(said) if word in _HAS), 0)
    together = [word for word in said[:verb] if _is_value(word)]
    are_several = "and" in said and not {"numbers", "students"}.isdisjoint(said)
    if len(together) > 1 and (are_several or "have" in said or "both" in said):
        # "Numbers 13 and 14 have 15"
        points = values[len(together) :]
        if len(points) != 1:
            raise ActionError(_AGAIN)
        return [(who, points[0]) for who in together]
    if len(values) == 1:
        return []
    if len(values) % 2:
        raise ActionError(_AGAIN)
    is_reversed = _CHANGES.isdisjoint(said) and _REVERSED.search(" ".join(said)) is not None
    whos, points = values[is_reversed::2], values[1 - is_reversed :: 2]
    return list(zip(whos, points, strict=True))


_REVERSED = re.compile(rf"(?:\d|\b{_NO_SCORE}|\b{_FULL_SCORE})(?: points?)? (?:for|to) ")


def _splits(number: str) -> Iterator[tuple[int, Points]]:
    """Every way in which two numbers may have been joined: "1218" is 1 and 218, or 12 and 18…"""
    if "." in number:
        who, what = number.split(".")
        yield int(who), int(what)
        return
    for at in range(1, len(number)):
        if number[at] != "0" or at == len(number) - 1:  # Nobody says "2 and 05".
            yield int(number[:at]), int(number[at:])


def read_number(text: str) -> Points | None:
    """The only number in an answer to "out of how many?", such as "20 points", or None."""
    said = _parts(text)
    numbers = [word for word in said if word[0].isdigit()]
    others = {word for word in said if not word[0].isdigit()}
    return _points(numbers[0]) if len(numbers) == 1 and others <= _AROUND_HIGHEST else None


# --- Words and numbers ------------------------------------------------------------------------


def _parts(text: str, more: Patterns = ()) -> list[str]:
    """The words in small letters, and all numbers in digits: "nine and a half" is "9.5"."""
    for pattern, clearer in (*_CLEARER, *more):
        text = pattern.sub(clearer, text)
    written = [re.sub(r"['’]", "", part.casefold()) for part in _PART.findall(text)]
    parts: list[str] = []
    at = 0
    while at < len(written):
        word = written[at]
        if parts and parts[-1] in ("number", "numbers") and word in SOUNDS_LIKE:
            parts.append(str(SOUNDS_LIKE[word]))  # "Numbers to 15 and 31"
            at += 1
        elif not (found := number_at(written, at)):
            parts.append(word)
            at += 1
        else:
            number, at = found
            half = next((h for h in (3, 2) if written[at : at + h] in _HALVES), 0)
            parts.append(f"{number}.5" if half else str(number))
            at += half
    return parts


_HALVES = (["and", "a", "half"], ["and", "half"])


def _is_value(word: str) -> bool:
    return word[0].isdigit() or word in (_NO_SCORE, _FULL_SCORE)


def _student(number: str) -> int:
    if not number.isdecimal():
        raise ActionError(_AGAIN)
    return int(number)


def _points(value: str, highest: Points = 0) -> Points | None:
    if value in (_NO_SCORE, _FULL_SCORE):
        return highest if value == _FULL_SCORE else None
    return int(value) if value.isdecimal() else float(value)
