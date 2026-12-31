"""Answers to questions. Sums are worked out exactly: "what is 15 percent of 240?".

Everything else goes to the AI model on this computer, which can be wrong, and says so.
"""

import ast
import math
import operator
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from voiceassist.actions.errors import ActionError
from voiceassist.core.dates import find_when
from voiceassist.core.language import STILL_LOADING
from voiceassist.core.numbers import number_at
from voiceassist.core.spelling import say_letters
from voiceassist.core.text import QUESTION_WORDS, politeness, words

_OPENINGS = re.compile(
    r"^(?:(?:what|how much) (?:is|are|does)|whats|what's|calculate|compute|work out) "
)
_ENDINGS = re.compile(r"(?: equals?| make| makes| is)?[\s?.!=]*$")
_DAYS_UNTIL = re.compile(
    r"^how many days (?:(?:are|is) (?:left|there|it) |left )?(?:until|till|to|before) (.+)$"
)
# The word is already spelled correctly, because speech recognition wrote it down.
_SPELL = re.compile(r"^how (?:do|would|can) (?:you|i|we) spell (?:the word )?(.+)$")
_PERCENT = r"(?: percent| ?%)"
_NUMBER = r"\d+(?:\.\d+)?"
# In this order. Everything that is left must be numbers and signs.
_SIGNS = tuple(
    (re.compile(pattern), sign)
    for pattern, sign in (
        (rf"({_NUMBER}){_PERCENT} of ", r"\1/100*"),
        (rf"^(.+) (?:plus|\+) ({_NUMBER}){_PERCENT}$", r"(\1)*(1+\2/100)"),
        (rf"^(.+) (?:minus|less|-) ({_NUMBER}){_PERCENT}$", r"(\1)*(1-\2/100)"),
        (rf"({_NUMBER}){_PERCENT} off ", r"(1-\1/100)*"),
        (r"\bthe square root of (?:the )?", "sqrt "),
        (r"\bsquare root of ", "sqrt "),
        (r"\b(?:a |one )?half of ", "1/2*"),
        (r"\b(?:a |one )?third of ", "1/3*"),
        (r"\b(?:a |one )?quarter of ", "1/4*"),
        (r"\b(\d+) quarters of ", r"\1/4*"),
        (r"\b(\d+) thirds of ", r"\1/3*"),
        (r"\b(?:twice|double) ", "2*"),
        (r" to the power of ", "**"),
        (r" squared", "**2"),
        (r" cubed", "**3"),
        (r" (?:multiplied by|times|x) ", "*"),
        (r" (?:divided by|over) ", "/"),
        (r" (?:plus|added to) ", "+"),
        (r" (?:minus|less) ", "-"),
        ("[×✕]", "*"),
        ("[÷:]", "/"),
        (r"\^", "**"),
        (rf"sqrt ({_NUMBER})", r"sqrt(\1)"),
    )
)
_ONLY_A_SUM = re.compile(r"(?:sqrt|[\d.+\-*/() ])+")
_LONGEST_SUM = 80
_LARGEST_POWER = 64
_LARGEST = 1e15
_THOUSANDS = {"thousand": 1_000, "million": 1_000_000}
_OPERATORS: dict[type, Callable[..., float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
}


_ASKS = QUESTION_WORDS | {
    *("is", "are", "was", "were", "do", "does", "did", "can", "could", "should", "explain")
}
_SHORTEST_QUESTION = 3  # words; "how come" is no question for an AI
_TASK = (
    "Answer the teacher's question in one or two short sentences, in plain words that can be read "
    "aloud. Only state what you are sure of. If you are not sure, or if the answer depends on "
    "today's news or on this computer, answer exactly: I don't know."
)
# Asked for everything at once, the model claims to know nothing, or makes things up. So it always
# gives a short answer first, and then only has to write that in another way.
_REWRITE = (
    "A teacher asked a question and got a short answer that is right. Write this answer in "
    "{length}, in plain words that can be read aloud.{wishes} Keep to these facts, and add no "
    "names, years or numbers."
)
_SHORT = "one or two short sentences", 90  # tokens, about 60 words
_DETAILED = "four to six sentences", 200
_NO_IDEA = "don't know"
_ASK_GOOGLE = "I don't know that. Say “search Google for” and your question."


def is_question(text: str) -> bool:
    said = words(text)
    said = said[politeness(said) :]
    return len(said) >= _SHORTEST_QUESTION and said[0] in _ASKS


def context_for(get: Callable[[str], Any]) -> str:
    """Prefix the system instructions for spoken answers and replies, never action selection."""
    context = get("answers.context")
    return f"{context}\nUse this context when answering.\n" if context else ""


def for_level(get: Callable[[str], Any]) -> str:
    """What to tell the AI model about the students, if the teacher chose a grade."""
    level = get("answers.level")
    if level == "anyone":
        return ""
    return f" It is for students in {level.capitalize()}, so use words that they know."


class Answers:
    def __init__(
        self,
        think: Callable[[str, str, int], str],
        will_think: Callable[[], bool],
        get: Callable[[str], Any],
    ) -> None:
        """The first two are explained in abilities.py. `get` looks up a setting."""
        self._think = think
        self._will_think = will_think
        self._get = get

    @property
    def are_detailed(self) -> bool:
        return self._get("answers.length") == "detailed"

    def answer(self, question: str, is_short: bool = True) -> str:
        if exact := work_out(question):
            return exact
        context = context_for(self._get)
        thought = self._ask(context + _TASK, question, _SHORT[1])
        if not thought and self._will_think():
            raise ActionError(STILL_LOADING)
        if not thought or _NO_IDEA in thought.replace("’", "'"):
            raise ActionError(_ASK_GOOGLE)
        wishes = for_level(self._get)
        if own := self._get("answers.instructions"):
            wishes += f" The teacher also wants this: {own.rstrip('.')}."
        if wishes or not is_short:
            length, tokens = _SHORT if is_short else _DETAILED
            task = _REWRITE.format(length=length, wishes=wishes)
            text = f"Question: {question}\nShort answer: {thought}"
            thought = self._ask(context + task, text, tokens) or thought
        return f"The AI model thinks: {thought}"

    def _ask(self, task: str, text: str, tokens: int) -> str:
        return " ".join(self._think(task, text, tokens).split())


def work_out(said: str, now: datetime | None = None) -> str:
    """The answer if it can be worked out exactly, or "" if this is something else."""
    text = _with_digits(said)
    if found := _SPELL.match(_ENDINGS.sub("", said.lower())):
        return f"{found[1]}: {say_letters(found[1])}."
    if found := _DAYS_UNTIL.match(_ENDINGS.sub("", text)):
        return _days_until(found[1], now or datetime.now())
    text = _OPENINGS.sub("", text)
    text = _ENDINGS.sub("", text)
    for pattern, sign in _SIGNS:
        text = pattern.sub(sign, text)
    is_sum = _ONLY_A_SUM.fullmatch(text) and re.search(r"[-+*/]|sqrt", text)
    if not is_sum or len(text) > _LONGEST_SUM:
        return ""
    try:
        return f"That is {_say(_value(ast.parse(text.strip(), mode='eval').body))}."
    except ZeroDivisionError:
        return "Nothing can be divided by zero."
    except (SyntaxError, ValueError, OverflowError, TypeError):
        return ""


def _with_digits(said: str) -> str:
    """ "What's twenty times 1,250?" -> "what's 20 times 1250?"."""
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", said.lower().strip())
    text = re.sub(r"(\w)-(?=[a-z])", r"\1 ", text)  # "twenty-five"
    parts = re.split(r"(\s+)", text)[::2]
    bare = [part.strip("?!.,") for part in parts]
    start = politeness(bare)
    parts, bare = parts[start:], bare[start:]
    written, at = [], 0
    while at < len(parts):
        found = number_at(bare, at) if not bare[at].isdecimal() else None
        value, end = found or (None, at + 1)
        if value is None and bare[at].isdecimal() and bare[at + 1 : at + 2] in map(list, _WORDS):
            value = int(bare[at])
        if value is not None and end < len(bare) and bare[end] in _THOUSANDS:
            value, end = value * _THOUSANDS[bare[end]], end + 1
            if more := number_at(bare, end):
                value, end = value + more[0], more[1]
        written.append(parts[at] if value is None else str(value))
        at = end
    return re.sub(r"(\d) point (\d)", r"\1.\2", " ".join(written))


_WORDS = [(word,) for word in _THOUSANDS]


def _value(node: ast.AST) -> float:
    """Only numbers, the four operations, powers and square roots. Nothing else is ever run."""
    match node:
        case ast.Constant(value=int() | float() as number):
            return number
        case ast.BinOp(left=left, op=sign, right=right) if type(sign) in _OPERATORS:
            a, b = _value(left), _value(right)
            if isinstance(sign, ast.Pow) and (abs(b) > _LARGEST_POWER or abs(a) > _LARGEST):
                raise OverflowError
            return _OPERATORS[type(sign)](a, b)
        case ast.UnaryOp(op=ast.USub(), operand=inner):
            return -_value(inner)
        case ast.Call(func=ast.Name(id="sqrt"), args=[inner], keywords=[]):
            return math.sqrt(_value(inner))
    raise ValueError


def _say(value: float) -> str:
    if isinstance(value, complex) or not abs(value) < _LARGEST:
        raise OverflowError
    if abs(value - round(value)) < 1e-9:
        return f"{round(value):,}"
    rounded = f"{value:,.4f}".rstrip("0")
    is_exact = abs(float(rounded.replace(",", "")) - value) < 1e-9
    return rounded if is_exact else f"about {f'{value:,.2f}'.rstrip('0').rstrip('.')}"


def _days_until(said: str, now: datetime) -> str:
    when, _ = find_when(f"on {said}", now)
    if when is None or when.repeat:
        return ""
    days = (when.at.date() - now.date()).days
    return f"That is {'today' if not days else 'tomorrow' if days == 1 else f'in {days} days'}."
