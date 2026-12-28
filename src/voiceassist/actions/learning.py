"""Learns how the user says things and what they usually do, from their answers and the history.

- Wordings: whoever says "yes" twice to "Did you mean…?" is not asked again. Only the very same
  sentence counts, because a similar one can mean the opposite.
- Habits: the same steps in the same order on several days. They are worked out from the history
  whenever they are needed, so nothing runs in the background, and they fade with the history.

It never does anything by itself. It only asks less, or suggests something.
"""

import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.core.commands import slot_for
from voiceassist.core.numbers import find_duration, find_number, find_slot, slot_of
from voiceassist.core.text import normalize
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf

WORDINGS = "wording"  # the shelves in the database
SETTLED = "settled"
ENABLED = "learning.enabled"  # the settings
_SINCE = "learning.since"
_TOLD = "learning.told"

_YESES = 2
_MOST_WORDINGS = 100
_DAYS = 3
_LOOKS_BACK = timedelta(weeks=8)
_PAUSE = timedelta(minutes=3)  # between two steps of a routine
_MOST_STEPS = 5
_AROUND = timedelta(hours=1)
_DAY = timedelta(days=1)
# What prepares something. "Next slide" is no habit, however often it is said.
_PREPARES = re.compile(
    r"(file\.open|app\.open|sound\.set|timer\.start|computer\.run (site http|new |folder |settings "
    r"|light |energy |quiet |(bluetooth on|web open|mode notes|record start)$))"
)
_ROUTINE = "computer.run routine "
_DEEDS = {"begin", "go", "make", "open", "put", "record", "set", "show", "start", "take", "turn"}
_NOTHING_YET = (
    "Nothing yet. I learn when you say yes to “Did you mean”, and from what you do on "
    f"{_DAYS} different days."
)


@dataclass(frozen=True)
class Wording:
    """The user's own words for something."""

    said: str  # as normalize() writes it
    means: str  # the phrase that it stands for
    times: int = 1  # how often it was confirmed or used

    @property
    def is_known(self) -> bool:
        return self.times >= _YESES


@dataclass(frozen=True)
class Settled:
    """Steps that became a routine or that nobody wants as one, so they are not suggested again."""

    steps: list[str]


@dataclass(frozen=True)
class Step:
    at: datetime
    what: str  # the same for "open file 1" and "open file number 1"
    phrase: str


@dataclass(frozen=True)
class Habit:
    steps: tuple[str, ...]
    phrases: tuple[str, ...]  # how the user says these steps
    days: int

    def __str__(self) -> str:
        *most, last = map(_as_deed, self.phrases)
        return f"{', '.join(most)} and {last}" if most else last


class Learning:
    """Keeps nothing in memory, so there may be one wherever it is needed."""

    def __init__(self, database: Database, clock: Callable[[], datetime] = datetime.now) -> None:
        self._database = database
        self._clock = clock
        self.wordings = Shelf(database, WORDINGS, Wording)
        self._settled = Shelf(database, SETTLED, Settled)

    @property
    def is_on(self) -> bool:
        return self._database.get(ENABLED)

    # --- Wordings -----------------------------------------------------------------------

    def known(self) -> list[Wording]:
        """What can be used from now on without asking."""
        if not self.is_on:
            return []
        return [entry.value for entry in self.wordings.all() if entry.value.is_known]

    def meaning_of(self, said: str) -> str:
        """The phrase that this stands for, or ""."""
        said = normalize(said)
        return next((wording.means for wording in self.known() if wording.said == said), "")

    def confirm(self, said: str, means: str) -> bool:
        """It did mean that. Returns True once this was said often enough to stop asking.

        Numbers are different each time, so sentences with one are left out.
        """
        said = normalize(said)
        if not (self.is_on and said) or find_number(said) or find_duration(said):
            return False
        entries = self.wordings.all()
        for entry in entries:
            if entry.value.said == said:
                times = entry.value.times + 1 if entry.value.means == means else 1
                self.wordings.put(entry.number, Wording(said, means, times))
                return times == _YESES
        if len(entries) >= _MOST_WORDINGS:
            self.wordings.remove(min(entries, key=lambda entry: entry.value.times).number)
        self.wordings.add(Wording(said, means))
        return False

    def reject(self, said: str) -> None:
        """It did not mean that, whatever was said about it before."""
        for entry in self.wordings.all():
            if entry.value.said == normalize(said):
                self.wordings.remove(entry.number)

    # --- Habits -------------------------------------------------------------------------

    def suggestion(self) -> Habit | None:
        """Steps that are worth a routine, if there are any."""
        if not self.is_on:
            return None
        done = [set(entry.value.steps) for entry in self._settled.all()]
        routines = [
            {normalize(step) for step in entry.value.steps}
            for entry in Shelf(self._database, ROUTINES, Routine).all()
        ]
        return _best(
            habit
            for habit in _habits(self._steps(), 2)
            if not any(settled.issuperset(habit.steps) for settled in done)
            and not any(steps.issuperset(map(normalize, habit.phrases)) for steps in routines)
        )

    def settle(self, habit: Habit) -> None:
        """Never suggest this again."""
        self._settled.add(Settled(list(habit.steps)))

    def usual(self) -> Habit | None:
        """What the user does at this time, best of all on this day of the week."""
        if not self.is_on:
            return None
        now, steps = self._clock(), self._steps(and_routines=True)
        nearby = {step.at for step in steps if _is_around(step.at, now)}
        same_day = {at for at in nearby if at.weekday() == now.weekday()}
        for begins in (same_day, nearby):
            if habit := _best(_habits(steps, 1, begins.__contains__)):
                return habit
        return None

    def _steps(self, and_routines: bool = False) -> list[Step]:
        """What the user did lately to prepare something, the oldest first."""
        since = max(_stamp(self._clock() - _LOOKS_BACK), self._database.get(_SINCE))
        meanings: dict[tuple[str, str], str] = {}  # The same few sentences come again and again.
        steps = []
        for at, phrase, action in self._database.done_since(since):
            if not _PREPARES.match(action) and not (and_routines and action.startswith(_ROUTINE)):
                continue
            what = meanings.setdefault((action, phrase), _meaning(action, phrase))
            if what:
                steps.append(Step(datetime.fromisoformat(at), what, phrase))
        return steps

    # --- Talking about it -----------------------------------------------------------------

    def report(self) -> str:
        if not self.is_on:
            return "I'm not learning. You can turn it on in Settings."
        parts, known = [], self.known()
        if known:
            best = max(known, key=lambda wording: wording.times)
            count = f"{len(known)} of your own wordings. For example," if len(known) > 1 else "that"
            parts.append(f"I know {count} “{best.said}” means “{best.means}”.")
        if habit := self.suggestion():
            parts.append(_offer(habit))
        return " ".join(parts) or _NOTHING_YET

    def news(self) -> str:
        """The suggestion, unless it was already mentioned."""
        habit = self.suggestion()
        if habit is None or (name := " + ".join(habit.steps)) == self._database.get(_TOLD):
            return ""
        self._database.set(_TOLD, name)
        return _offer(habit)

    def forget(self) -> None:
        """Begin anew. The history stays, but what is in it so far no longer counts."""
        self.wordings.clear()
        self._settled.clear()
        self._database.set_many({_SINCE: _stamp(self._clock()), _TOLD: ""})


def _stamp(at: datetime) -> str:
    """The way in which the history writes the time."""
    return at.isoformat(" ", "seconds")


def _meaning(action: str, phrase: str) -> str:
    """The action with its number, which is either a part of the action or of what was said."""
    name, _, target = action.partition(" ")
    slot = slot_for(name, "") or slot_of(target)
    if not slot:
        return action
    is_fixed = bool(target) and slot not in target
    found = find_slot(slot, target if is_fixed else phrase)
    return f"{name} {target if slot in target else ''} {found.value}" if found else ""


def _is_around(at: datetime, now: datetime) -> bool:
    apart = abs(at - now) % _DAY
    return min(apart, _DAY - apart) <= _AROUND


def _habits(
    steps: Sequence[Step],
    at_least: int,
    begins: Callable[[datetime], bool] = lambda _: True,
) -> list[Habit]:
    """Everything that was done in the same order on enough days, with at least so many steps."""
    days: dict[tuple[str, ...], set[date]] = defaultdict(set)
    phrases: dict[tuple[str, ...], tuple[str, ...]] = {}
    for start, first in enumerate(steps):
        if not begins(first.at):
            continue
        row: list[Step] = []
        for step in steps[start : start + _MOST_STEPS]:
            is_apart = row and step.at - row[-1].at > _PAUSE
            if is_apart or any(step.what == earlier.what for earlier in row):
                break
            row.append(step)
            if len(row) >= at_least:
                key = tuple(one.what for one in row)
                days[key].add(first.at.date())
                phrases[key] = tuple(one.phrase for one in row)
    return [Habit(key, phrases[key], len(on)) for key, on in days.items() if len(on) >= _DAYS]


def _best(habits: Iterable[Habit]) -> Habit | None:
    """The one that saves the most sentences."""
    return max(habits, key=lambda h: (h.days * len(h.steps), len(h.steps)), default=None)


def _as_deed(phrase: str) -> str:
    """For after "you often": "open file number 1", or "say “volume 60 percent”"."""
    if phrase.partition(" ")[0].lower() not in _DEEDS:
        return f"say “{phrase}”"
    return re.sub(r"\bmy\b", "your", phrase)


def _offer(habit: Habit) -> str:
    return (
        f"You often {habit}. I can make that a routine. "
        "You find it on the Organizer page, under Learned."
    )
