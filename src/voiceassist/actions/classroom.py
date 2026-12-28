"""Helpers for the class: who is next, groups, a scoreboard, and how loud it is."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from secrets import SystemRandom

from voiceassist.actions.display import Board, NoiseMeter, Show
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.timetable import Timetable
from voiceassist.core.numbers import Value
from voiceassist.core.settings import SettingError
from voiceassist.core.text import SMALL_NUMBERS, by_name, words
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Entry, Shelf

CLASSES, TEAMS = "class", "team"  # the shelves in the database
# The settings that remember which class was chosen by hand, and when.
CURRENT_CLASS, CHOSEN_AT = "class.current", "class.chosen_at"
_NO_CLASS = "There is no class list yet. Add one on the Organizer page."
_NAME_SECONDS = 10
_SCORE_SECONDS = 8
_LINES = 15  # of names below each other
_LONG_NAME = 5  # letters; shorter names of teams, such as A and B, must be exact
_AROUND_A_TEAM = {"team", "teams", "group", "the"}
_TEAM_A = re.compile(r"\bteam ?mates?\b", re.IGNORECASE)  # how "team A" is often written down
_RANDOM = SystemRandom()


@dataclass(frozen=True)
class ClassList:
    name: str
    students: list[str]
    had_turn: list[str] = field(default_factory=list)  # who was picked already


@dataclass(frozen=True)
class Team:
    name: str
    points: int = 0


class Classes:
    """The class lists, and the one that is meant when nobody says which."""

    def __init__(self, database: Database, clock: Callable[[], datetime] = datetime.now) -> None:
        self._database = database
        self._clock = clock
        self._timetable = Timetable(database, clock)
        self.shelf = Shelf(database, CLASSES, ClassList)

    def current(self) -> Entry[ClassList]:
        """The one from the timetable, unless another one was chosen since that lesson began."""
        classes = [entry for entry in self.shelf.all() if entry.value.students]
        if not classes:
            raise ActionError(_NO_CLASS)
        if meant := self._timetable.meant():
            name, since = meant
            found = next((entry for entry in classes if entry.value.name == name), None)
            if found and since.isoformat() > self._database.get(CHOSEN_AT):
                return found
        chosen = self._database.get(CURRENT_CLASS)
        return next((entry for entry in classes if entry.number == chosen), classes[0])

    def named(self, name: str) -> ClassList:
        """Its records may still be there when the list is gone."""
        found = (entry.value for entry in self.shelf.all() if entry.value.name == name)
        return next(found, ClassList(name, []))

    def use(self, number: int) -> None:
        self._database.set(CURRENT_CLASS, number)
        self._database.set(CHOSEN_AT, self._clock().isoformat())


class Classroom:
    def __init__(
        self,
        database: Database,
        show: Show,
        shuffle: Callable[[list[str]], None] = _RANDOM.shuffle,
    ) -> None:
        self._show = show
        self._shuffle = shuffle
        self._classes = Classes(database)

    def do(self, what: str, said: Value | None) -> str:
        match what:
            case "use":
                return self._use(str(said))
            case "groups":
                return self._make_groups(int(said or 0))
            case "size":
                students = len(self._classes.current().value.students)
                return self._make_groups(max(1, round(students / max(1, int(said or 1)))))
            case "again":
                entry = self._classes.current()
                self._classes.shelf.put(entry.number, replace(entry.value, had_turn=[]))
                return "Everyone can be picked again."
            case "list":
                group = self._classes.current().value
                rows = tuple((str(i), name) for i, name in enumerate(group.students, start=1))
                self._show(Board(group.name, rows, columns=_list_columns(len(rows))))
                return ""
            case "hide":
                self._show(Board())
                return ""
        return self._pick()

    def _pick(self) -> str:
        """Nobody comes twice before everyone had a turn."""
        entry = self._classes.current()
        group = entry.value
        turns = [name for name in group.had_turn if name in group.students]
        waiting = [name for name in group.students if name not in turns]
        if not waiting:
            # In a new round, the last one should not come again at once.
            waiting = [name for name in group.students if name != turns[-1]] or [*group.students]
            turns = []
        self._shuffle(waiting)
        name = waiting[0]
        turns.append(name)
        self._classes.shelf.put(entry.number, replace(group, had_turn=turns))
        self._show(Board(rows=((name, ""),), seconds=_NAME_SECONDS))
        return f"{name}. That was everyone." if len(turns) == len(group.students) else f"{name}."

    def _make_groups(self, count: int) -> str:
        students = list(self._classes.current().value.students)
        if not 1 <= count <= len(students):
            raise ActionError(f"I can't make {count} groups of {len(students)} students.")
        self._shuffle(students)
        groups = [students[i::count] for i in range(count)]
        rows = tuple((str(i), ", ".join(group)) for i, group in enumerate(groups, start=1))
        self._show(Board("Groups", rows))
        sizes = sorted({len(group) for group in groups})
        return f"{count} groups of {' or '.join(map(str, sizes))}."

    def _use(self, said: str) -> str:
        found = by_name(said, self._classes.shelf.all(), lambda entry: entry.value.name)
        if found is None:
            raise ActionError(f"There is no class called “{said}”.")
        self._classes.use(found.number)
        return f"This is {found.value.name} now, with {len(found.value.students)} students."


class Scoreboard:
    def __init__(self, shelf: Shelf[Team], show: Show) -> None:
        self._shelf = shelf
        self._show = show
        self._stays = False  # until someone says "hide the score"

    def do(self, what: str, said: Value | None) -> str:
        match what:
            case "show":
                self._stays = bool(self._shelf.all())
                return self._draw()
            case "hide":
                self._stays = False
                self._show(Board())
                return ""
            case "reset":
                self._shelf.clear()
                self._show(Board())
                return "The score starts again."
        return self._add(str(said), int(what))

    def _add(self, said: str, points: int) -> str:
        said = _TEAM_A.sub("team A", said)
        teams = self._shelf.all()
        wanted = _key(said)
        team = next((entry for entry in teams if _key(entry.value.name) == wanted), None)
        if team is None and len(wanted) >= _LONG_NAME:
            long = [entry for entry in teams if len(_key(entry.value.name)) >= _LONG_NAME]
            team = by_name(wanted, long, lambda entry: _key(entry.value.name))
        if team:
            return self._change(team, points)
        name = said[:1].upper() + said[1:]
        if teams:  # It may just have been misheard.
            question = f"There is no “{name}” yet. Should I add it?"
            raise NeedsYes(question, lambda: self._begin(name, points))
        return self._begin(name, points)

    def _begin(self, name: str, points: int) -> str:
        team = Team(name)
        return self._change(Entry(self._shelf.add(team), team), points)

    def _change(self, entry: Entry[Team], points: int) -> str:
        team = replace(entry.value, points=entry.value.points + points)
        self._shelf.put(entry.number, team)
        self._draw()
        return f"{team.name} has {team.points}."

    def _draw(self) -> str:
        teams = [entry.value for entry in self._shelf.all()]
        if not teams:
            raise ActionError("There is no score yet. Say “point for team A”.")
        rows = tuple((team.name, str(team.points)) for team in teams)
        self._show(Board("Score", rows, 0 if self._stays else _SCORE_SECONDS))
        return f"{', '.join(f'{name} {points}' for name, points in rows)}."


def noise_meter(database: Database, show: Show) -> Callable[[str, Value | None], str]:
    """What can be said about it. The window does the rest; see ui/projector.py."""

    def do(what: str, said: Value | None) -> str:
        if what == "limit":
            limit = int(said or 0)
            try:
                database.set("noise.limit", limit)
            except SettingError:
                raise ActionError("The noise limit must be from 10 to 100 percent.") from None
            return f"More than {limit} percent is too loud now."
        show(NoiseMeter(what == "show"))
        return ""

    return do


def _list_columns(students: int) -> int:
    """So that everyone fits on the screen in letters that can be read from the back."""
    return 1 + (students > _LINES) + (students > 2 * _LINES)


def _key(name: str) -> str:
    """ "Team A", "team a" and "the A team" are the same, and so are "Team 1" and "team one"."""
    kept = [word for word in words(name) if word not in _AROUND_A_TEAM]
    return " ".join(str(SMALL_NUMBERS.get(word, word)) for word in kept) or " ".join(words(name))
