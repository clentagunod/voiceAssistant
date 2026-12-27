"""Reads letters that were spelled out: "capital A, B as in boy, 3" is "Ab3".

Speech recognition writes "A", "ay" or "eh" for the same letter, and always in capitals. So a
letter is small unless "capital" was said in front of it.
"""

import re

from rapidfuzz.fuzz import ratio

from voiceassist.core.text import SMALL_NUMBERS

# How letters sound when speech recognition takes them for words.
_LETTERS = {
    word: letter
    for letter, sounds in {
        "a": "ay eh hey",
        "b": "be bee",
        "c": "see sea",
        "d": "dee",
        "e": "ee",
        "f": "ef eff",
        "g": "gee jee",
        "h": "aitch age",
        "i": "eye aye",
        "j": "jay",
        "k": "kay okay ok",
        "l": "el ell",
        "m": "em",
        "n": "en",
        "o": "oh",
        "p": "pee pea",
        "q": "queue cue hue",
        "r": "are ar",
        "s": "ess es yes",
        "t": "tee tea",
        "u": "you",
        "v": "vee",
        "w": "doubleyou doubleu",
        "x": "ex",
        "y": "why",
        "z": "zee zed",
    }.items()
    for word in (letter, *sounds.split())
}
# Pilots and radio operators spell this way, because these words cannot be mixed up.
_RADIO_WORDS = (
    "alpha alfa bravo charlie delta echo foxtrot golf hotel india juliet juliett kilo lima "
    "mike november oscar papa quebec romeo sierra tango uniform victor whiskey yankee zulu xray"
)
_RADIO = {word: word[0] for word in _RADIO_WORDS.split()}
_LIKE_A_RADIO_WORD = 75  # "tano" is tango, "hilo" is kilo
_DIGITS = {"won": "1", "to": "2", "too": "2", "free": "3", "tree": "3", "for": "4", "ate": "8"}
_SIGNS = {
    "dot": ".",
    "point": ".",
    "period": ".",
    "full stop": ".",
    "comma": ",",
    "colon": ":",
    "semicolon": ";",
    "at sign": "@",
    "at": "@",
    "underscore": "_",
    "under score": "_",
    "dash": "-",
    "hyphen": "-",
    "minus": "-",
    "plus": "+",
    "equals": "=",
    "slash": "/",
    "forward slash": "/",
    "backslash": "\\",
    "back slash": "\\",
    "hash": "#",
    "hashtag": "#",
    "number sign": "#",
    "pound sign": "#",
    "exclamation mark": "!",
    "exclamation point": "!",
    "question mark": "?",
    "dollar": "$",
    "dollar sign": "$",
    "percent": "%",
    "percent sign": "%",
    "ampersand": "&",
    "and sign": "&",
    "star": "*",
    "asterisk": "*",
    "caret": "^",
    "tilde": "~",
    "vertical bar": "|",
    "open parenthesis": "(",
    "close parenthesis": ")",
    "open bracket": "[",
    "close bracket": "]",
    "open brace": "{",
    "close brace": "}",
    "less than": "<",
    "greater than": ">",
    "quote": '"',
    "quotation mark": '"',
    "apostrophe": "'",
    "space": " ",
    "tab": "\t",
    "next field": "\t",
    "enter": "\n",
}
_NAMES = {sign: name for name, sign in reversed(_SIGNS.items())}
_WRITTEN = "@_-+=/\\#!?$%&*^~|()[]{}<>"  # speech recognition may write a sign itself
_PARTS = re.compile(rf"[A-Za-z]+|\d|[{re.escape(_WRITTEN)}]")
_ONE_WORD = re.compile(r"['’]|(?<=x)-(?=ray)|(?<=double)[ -](?=u\b|you\b)", re.IGNORECASE)
_THE_LETTER = re.compile(r"\bthe (?=letters?\b|number\b|digit\b)", re.IGNORECASE)
# "ZMA-3" may be "Z, M, A, three", or the same with a dash. So it is better to ask again.
_UNCLEAR = re.compile(r"\w-\w")
_LONG_SIGN = 2  # words
_CAPITAL = {"capital", "capitals", "uppercase", "upper", "big"}
_SMALL = {"small", "lowercase", "lower", "little"}
_BETWEEN = {"letter", "letters", "case", "number", "digit", "then", "and"}
_TIMES = {"double": 2, "triple": 3}
# "As in", and what else speech recognition writes for it.
_AS, _IN = {"as", "is", "has"}, {"in", "an", "and"}
_FOR = {"for", "like"}


def spell(text: str) -> str | None:
    """What was spelled, or None if any part of it is something else."""
    text = _THE_LETTER.sub("", _ONE_WORD.sub("", text))
    if _UNCLEAR.search(text):
        return None
    said = []
    for part in _PARTS.findall(text):
        # "ABC" is three letters that were said quickly.
        said += part.lower() if part.isupper() else [part.lower()]
    if not said:
        return "." if text.strip() == "." else None
    found, at = "", 0
    capital = all_of_them = False
    while at < len(said):
        word = said[at]
        if word in _CAPITAL or word in _SMALL:
            capital = word in _CAPITAL
            all_of_them = capital and (word == "capitals" or said[at + 1 : at + 2] == ["letters"])
            at += 1
            continue
        if word in _BETWEEN and " ".join(said[at : at + _LONG_SIGN]) not in _SIGNS:
            at += 1
            continue
        part, at = _part_at(said, at)
        if not part:
            return None
        found += part.upper() if capital else part
        capital = all_of_them
    return found or None


def say_letters(text: str) -> str:
    """ "Ab3." -> "capital A, B, 3, dot", for reading it back."""
    return ", ".join(_say(letter) for letter in text)


def _say(letter: str) -> str:
    if letter in _NAMES:
        return _NAMES[letter]
    return f"capital {letter}" if letter.isupper() else letter.upper()


def _part_at(said: list[str], at: int) -> tuple[str, int]:
    """The letters, digits or sign at this place, and where the next one is. "" if there is none."""
    word, sign = said[at], " ".join(said[at : at + _LONG_SIGN])
    if sign in _SIGNS:
        return _SIGNS[sign], at + _LONG_SIGN
    if word in _TIMES and at + 1 < len(said):
        part, end = _part_at(said, at + 1)
        return part * _TIMES[word], end
    if example := _example_after(said, at + 1):
        return example  # "B as in boy": the word is clearer than the letter
    if word in SMALL_NUMBERS:
        return _number_at(said, at)
    for meanings in (_DIGITS, _LETTERS, _RADIO, _SIGNS):
        if word in meanings:
            return meanings[word], at + 1
    if word in _WRITTEN or word.isdecimal():
        return word, at + 1
    if re.search("[sz]e?$", word) and not _IN.isdisjoint(said[at + 1 : at + 2]):
        return (said[at + 2][0] if at + 2 < len(said) else ""), at + 3  # "Ours in rain" is an R.
    likeness, radio = max((ratio(word, radio), radio) for radio in _RADIO)
    return (radio[0] if likeness >= _LIKE_A_RADIO_WORD else ""), at + 1


def _example_after(said: list[str], at: int) -> tuple[str, int] | None:
    """The first letter of the word in "as in boy" or "for boy". But "for" may also be a 4."""
    first, *others = [*said[at : at + 2], ""]
    as_in = first in _AS and others[0] in _IN
    if not as_in and first not in _FOR:
        return None
    end = at + 1 + as_in
    end += said[end : end + 1] in (["the"], ["a"], ["an"]) and end + 1 < len(said)
    example = said[end] if end < len(said) else ""
    if not example or example in _CAPITAL | _SMALL | _BETWEEN:
        return None
    is_example = as_in or example in _RADIO or not _part_at(said, end)[0]
    return (example[0], end + 1) if is_example else None


def _number_at(said: list[str], at: int) -> tuple[str, int]:
    """ "twenty three" is 23."""
    value = SMALL_NUMBERS[said[at]]
    ones = SMALL_NUMBERS.get(said[at + 1], 0) if at + 1 < len(said) else 0
    if value >= 20 and 0 < ones < 10:
        return str(value + ones), at + 2
    return str(value), at + 1
