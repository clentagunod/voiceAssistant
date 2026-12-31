"""Small text helpers shared by the matcher and the assistant."""

import re
from collections.abc import Callable, Iterable
from itertools import permutations

from rapidfuzz.fuzz import ratio

POLITE = {"please", "um", "uh", "okay", "ok", "kindly", "now", "hey"}
QUESTION_WORDS = {"what", "whats", "who", "whos", "when", "where", "why", "which", "how"}
_LEAD_INS = re.compile(r"^(?:(?:can|could|would|will) you|let us|lets|i want to|i want you to) ")
_SMALL_WORDS = (
    {"a", "an", "the", "to", "of", "our", "my", "your"}
    | {"it", "this", "that", "these", "them", "here", "me"}
    | {"is", "and", "up", "go"}
)
_SAME_NAME = 75  # from 0 to 100
_NEGATIONS = {"dont", "not", "never", "wont", "cant", "cannot", "didnt", "doesnt", "isnt"}


def words(text: str) -> list[str]:
    """Lower-case words with punctuation removed: "Don't stop!" -> ["dont", "stop"]."""
    return re.findall(r"[^\W_]+", re.sub(r"['’]", "", text.casefold()))


_ONES = (
    ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
    + ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen")
    + ("seventeen", "eighteen", "nineteen")
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
SMALL_NUMBERS = {
    **{word: value for value, word in enumerate(_ONES)},
    **{word: value * 10 for value, word in enumerate(_TENS) if word},
}


def _spell(word: str) -> str:
    """Write a small number the way it is said, so "unit 21" is the same as "unit twenty one"."""
    if not re.fullmatch(r"\d{1,2}", word, re.ASCII):
        return word
    tens, ones = divmod(int(word), 10)
    if int(word) < len(_ONES):
        return _ONES[int(word)]
    return f"{_TENS[tens]} {_ONES[ones]}" if ones else _TENS[tens]


def normalize(text: str) -> str:
    """Drop punctuation, politeness and lead-ins, unless that would leave nothing."""
    everything = [_spell(word) for word in words(text)]
    kept = " ".join(word for word in everything if word not in POLITE)
    return _LEAD_INS.sub("", kept) or " ".join(everything)


def politeness(said: list[str]) -> int:
    """How many words at the start only are polite, as in "please could you search for …"."""
    count = 0
    while count < len(said) and (said[count] in POLITE or not said[count]):
        count += 1
    lead_in = _LEAD_INS.match(" ".join(said[count:]))
    return count + len(lead_in[0].split()) if lead_in else count


# Neural models rate opposites as similar ("open the slides" and "close the slides").
# Words on one line rule each other out.
_OPPOSITES: list[tuple[set[str], ...]] = [
    (
        {"open", "start", "begin", "show"},
        {"close", "end", "stop", "finish", "exit", "quit", "hide"},
    ),
    ({"next", "forward"}, {"previous", "back", "backward"}),
    ({"next"}, {"previous"}, {"first", "beginning", "start"}, {"last", "final", "end"}),
    ({"show", "unhide", "on"}, {"hide", "off"}),
    ({"add", "insert"}, {"delete", "remove"}),
    ({"up", "louder", "increase", "raise"}, {"down", "softer", "quieter", "decrease", "lower"}),
    ({"bigger", "larger", "increase", "more"}, {"smaller", "decrease", "less"}),
    ({"in"}, {"out"}),
    ({"left"}, {"right"}),
    ({"top", "above", "front"}, {"bottom", "below", "back", "behind"}),
    ({"above", "before"}, {"below", "after"}),
    ({"horizontal", "horizontally"}, {"vertical", "vertically"}),
    ({"mute"}, {"unmute"}),
    ({"minimize", "minimise"}, {"maximize", "maximise"}),
    ({"undo"}, {"redo"}),
    ({"group"}, {"ungroup"}),
    ({"file", "document"}, {"note"}, {"reminder"}, {"slide"}, {"tab"}),
]


def are_opposites(text: str, other: str) -> bool:
    """True if one asks for the reverse of the other, such as open and close."""
    mine, theirs = set(text.split()), set(other.split())
    for sides in _OPPOSITES:
        for side, reverse in permutations(sides, 2):
            if mine & side and theirs & reverse and not mine & reverse and not theirs & side:
                return True
    return False


# "Print file 2" is close to "open file 2" and "save file 2", but it means neither.
# Verbs on one line mean the same.
_VERBS: list[set[str]] = [
    {"close", "exit", "quit", "end", "stop", "finish", "leave"},
    {"hide", "minimize", "minimise"},
    {"maximize", "maximise"},
    {"delete", "remove", "erase"},
    {"copy", "duplicate"},
    {"send", "share", "email", "mail", "upload"},
    {"print"},
    {"save"},
    {"rename"},
]


def wants_something_else(text: str, phrase: str, has_slot: bool) -> bool:
    """True if it begins with a verb that is missing in this phrase, also in other words.

    A phrase with a number or free text must have that verb. Others only must not begin with
    another one.
    """
    # "Is Firefox open?" should never launch it, even if opening it is switched on.
    if (
        text.startswith(("is ", "check if "))
        and text.endswith((" open", " running"))
        and phrase.startswith(("open ", "start "))
    ):
        return True
    mine, theirs = _verbs_at_the_start(text), _verbs_at_the_start(phrase)
    return bool(mine) and (has_slot or bool(theirs)) and mine.isdisjoint(phrase.split())


def _verbs_at_the_start(text: str) -> set[str]:
    first = text.partition(" ")[0]
    return next((verbs for verbs in _VERBS if first in verbs), set())


def key_words(text: str) -> list[str]:
    """The words that carry the meaning, or all of them if there are only small ones."""
    everything = text.split()
    return [word for word in everything if word not in _SMALL_WORDS] or everything


def is_negated(text: str) -> bool:
    return not _NEGATIONS.isdisjoint(words(text))


_SOUND_RULES = [
    (re.compile(pattern), replacement)
    for pattern, replacement in (
        (r"^(?:kn|gn|pn)", "n"),
        (r"^wr", "r"),
        (r"^wh", "w"),
        (r"ph", "f"),
        (r"ght", "t"),
        (r"gh", "k"),
        (r"[sc]h|t?ch|tio|sio", "x"),
        (r"ck|qu?|x(?=$)", "k"),
        (r"c(?=[eiy])", "s"),
        (r"[cg]", "k"),
        (r"z", "s"),
        (r"d", "t"),
        (r"v", "f"),
        (r"b", "p"),
    )
]


def sound_key(text: str) -> str:
    """Rough spelling of how words sound, so "neck slide" ends up close to "next slide"."""
    keys = []
    for word in text.split():
        # "next" -> "nekst", but keep the sh/ch marker "x" produced by the rules separate.
        word = re.sub(r"x", "ks", word)
        for pattern, replacement in _SOUND_RULES:
            word = pattern.sub(replacement, word)
        body = re.sub(r"[aeiouyhw]", "", word[1:])
        # In speech the last "t" of "next" or "first" disappears before another word.
        keys.append(re.sub(r"(?<=[ks])t$", "", word[:1] + body))
    return re.sub(r"(.)\1+", r"\1", "".join(keys))


def rough_sound(text: str) -> str:
    """The sound key of all words together. Any vowel at the start counts as the same one."""
    return re.sub(r"^[aeiouh]", "a", sound_key("".join(text.split())))


def vowels(text: str) -> str:
    """What the sound key leaves out. It tells "cut" from "cat"."""
    return re.sub(r"[^aeiou]", "", text)


def by_name[T](said: str, things: Iterable[T], name: Callable[[T], str]) -> T | None:
    """The one whose name sounds most like what was said, if it is close enough."""

    def likeness(thing: T) -> float:
        wanted, has = (" ".join(words(text)) for text in (said, name(thing)))
        return max(ratio(wanted, has), 0.95 * ratio(sound_key(wanted), sound_key(has)))

    best = max(things, key=likeness, default=None)
    return best if best is not None and likeness(best) >= _SAME_NAME else None
