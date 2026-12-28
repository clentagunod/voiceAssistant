"""The countdown for the class: one length of time, or several steps in a row.

It only runs while the assistant is on. What it looks like is in ui/projector.py.
"""

import math
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from voiceassist.actions.display import Countdown, Show
from voiceassist.actions.errors import ActionError
from voiceassist.core.numbers import Value, durations_in, say_duration, with_clear_times
from voiceassist.core.text import QUESTION_WORDS, politeness, words

_NOT_RUNNING = "No timer is running."
_HOW_TO_SAY_STEPS = "Say it like this: 5 minutes group work, then 3 minutes sharing."
_LAST_STEP = "There is no next step."
_ON_TIME = 5  # seconds; a warning that comes later than this says what is really left
_A_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_LONGEST_NAME = 6  # words
# "Set a timer for 5 minutes reading, then …" and "first we read for 5 minutes, then …".
_BEFORE_THE_STEPS = {
    "set",
    "start",
    "a",
    "the",
    "timer",
    "countdown",
    "steps",
    "for",
    "with",
    "to",
    "of",
} | {"first", "we", "they", "you", "have", "give", "them", "us", "do"}
_AROUND_A_NAME = {
    "then",
    "than",
    "and",
    "after",
    "that",
    "afterwards",
    "followed",
    "by",
    "next",
    "finally",
} | {"lastly", "first", "of", "for", "the", "a", "an", "to", "with", "we", "they", "you"}
_OTHER_WISHES = {"remind", "wake", "alarm", "skip", "rewind", "forward", "later", "ago"}
_ASKS = QUESTION_WORDS | {"is", "are", "was", "were", "does", "did", "should"}


@dataclass(frozen=True)
class Step:
    seconds: int
    name: str = ""  # such as "group work"

    def __str__(self) -> str:
        return f"{say_duration(self.seconds)} {self.name}".strip()


class Timer:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._ends: float | None = None
        self.steps: list[Step] = []  # the one that is running, and what comes after it

    def start(self, *steps: Step) -> None:
        """A new countdown replaces the one before."""
        self.steps = list(steps)
        self._ends = self._clock() + self.steps[0].seconds if steps else None

    def cancel(self) -> None:
        self.start()

    def add(self, seconds: int) -> None:
        if self._ends is not None:
            self._ends += seconds
            self.steps[0] = replace(self.steps[0], seconds=self.steps[0].seconds + seconds)

    @property
    def ends(self) -> float | None:
        """When the step that is running is over, or None if no timer is running."""
        return self._ends

    @property
    def left(self) -> int | None:
        """Seconds to go, or None if no timer is running."""
        return None if self._ends is None else max(0, math.ceil(self._ends - self._clock()))

    def is_up(self) -> bool:
        """True once, when the time of a step is over. Then the next one begins."""
        if self._ends is None or self._clock() < self._ends:
            return False
        self.start(*self.steps[1:])
        return True


class ClassTimer:
    """What can be said about it, and what it says by itself."""

    def __init__(
        self, show: Show, warn_before: Callable[[], int] = lambda: 0, timer: Timer | None = None
    ) -> None:
        """`warn_before` is how many seconds before the end it says so, or 0 for never."""
        self._show = show
        self._warn_before = warn_before
        self._timer = timer or Timer()
        self._is_warned = False
        self._is_shown = False
        self._is_small = False

    def do(self, what: str, said: Value | None) -> str:
        match what:
            case "show" | "small":
                self._is_shown, self._is_small = True, what == "small"
                if said is not None:
                    return self.start(int(said))
                self._left()
                self._draw()
                return ""
            case "hide":
                self._hide()
                return ""
            case "add":
                self._left()
                self._timer.add(int(said or 0))
                self._is_warned = self._left() <= self._warning_of_this_step()
                self._draw()
                return self.tell()
            case "skip":
                self._left()
                if len(self._timer.steps) < 2:
                    raise ActionError(_LAST_STEP)
                self._begin(self._timer.steps[1:])
                return f"{self._timer.steps[0]}."
        steps = steps_in(str(said))
        if not steps:
            raise ActionError(_HOW_TO_SAY_STEPS)
        self._is_shown = True  # The class has to see which one it is.
        self._begin(steps)
        return f"{', then '.join(map(str, steps))}."

    def start(self, seconds: int) -> str:
        self._begin([Step(seconds)])
        return f"The timer is set for {say_duration(seconds)}."

    def tell(self) -> str:
        return f"{say_duration(self._left())} left."

    def cancel(self) -> str:
        self._left()
        self._timer.cancel()
        self._hide()
        return "The timer is off."

    @property
    def is_running(self) -> bool:
        return self._timer.left is not None

    def warning(self) -> str:
        """That the time is almost over, once for each step that is long enough for it."""
        left = self._timer.left
        if not left or self._is_warned or left > (before := self._warning_of_this_step()):
            return ""
        self._is_warned = True
        return f"{say_duration(before if before - left <= _ON_TIME else left)} left."

    def news(self) -> str:
        """That the time is up, and what comes next."""
        if not self._timer.is_up():
            return ""
        self._is_warned = False
        if self._timer.steps:
            self._draw()
            return f"Time is up! Next: {self._timer.steps[0]}."
        self._is_shown = False  # The window leaves the zero there for a moment.
        return "Time is up!"

    def _begin(self, steps: Sequence[Step]) -> None:
        self._timer.start(*steps)
        self._is_warned = False
        self._draw()

    def _left(self) -> int:
        if (left := self._timer.left) is None:
            self._is_shown = False
            raise ActionError(_NOT_RUNNING)
        return left

    def _hide(self) -> None:
        self._is_shown = False
        self._show(Countdown())

    def _draw(self) -> None:
        if self._is_shown:
            now, *later = self._timer.steps
            then = str(later[0]) if later else ""
            warning = self._warning_of_this_step()
            self._show(Countdown(self._timer.ends, now.name, then, warning, self._is_small))

    def _warning_of_this_step(self) -> int:
        """How many seconds before its end, or 0 if it is too short for a warning."""
        before = self._warn_before()
        return before if self._timer.steps[0].seconds >= 2 * before else 0


def steps_in(text: str) -> list[Step]:
    """ "5 minutes group work, then 3 minutes sharing" as steps, or [] if it is something else.

    The time may also come last: "think for one minute, then share for two minutes".
    """
    written = _A_WORD.findall(with_clear_times(text))
    said = ["".join(words(word)) for word in written]
    times = list(durations_in(said))
    first = politeness(said)
    if len(times) < 2 or said[first] in _ASKS or not _OTHER_WISHES.isdisjoint(said):
        return []
    while first < times[0][1] and said[first] in _BEFORE_THE_STEPS:
        first += 1
    if first == times[0][1]:
        ends = [start for _, start, _ in times[1:]] + [len(said)]
        places = [(end, until) for (_, _, end), until in zip(times, ends, strict=True)]
    elif times[-1][2] == len(said):
        starts = [first] + [end for _, _, end in times[:-1]]
        places = [(since, start) for (_, start, _), since in zip(times, starts, strict=True)]
    else:
        return []
    names = [_name(written[start:end]) for start, end in places]
    if any(len(name.split()) > _LONGEST_NAME for name in names):
        return []
    return [Step(seconds, name) for (seconds, _, _), name in zip(times, names, strict=True)]


def _name(written: list[str]) -> str:
    """Without the small words around it: "of group work and then" is "group work"."""
    while written and written[-1].lower() in _AROUND_A_NAME:
        written = written[:-1]
    while written and written[0].lower() in _AROUND_A_NAME:
        written = written[1:]
    return " ".join(written)
