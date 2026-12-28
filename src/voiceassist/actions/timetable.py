"""The timetable: which class comes when.

So it can say what comes next, use the right class list by itself, and offer a routine when a
lesson begins.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from voiceassist.actions.errors import ActionError
from voiceassist.core.dates import When, find_when, say_time, say_when
from voiceassist.core.numbers import Value, say_duration
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Entry, Shelf

TIMETABLE = "timetable"  # the shelf in the database

_EMPTY = "Your timetable is empty. Fill it in on the Organizer page."
_WEEK = 7  # days
_EARLY = timedelta(minutes=10)  # So long before a lesson, its class is the one that is meant.
_SOON = timedelta(hours=2)
_OFFERS_FOR = timedelta(minutes=3)  # After that, the lesson has begun without it.
_LOOK_EVERY = timedelta(seconds=5)  # Looking into the database all the time costs power.


@dataclass(frozen=True)
class Lesson:
    class_name: str
    days: str  # weekdays such as "024", counted from Monday
    begins: str  # "08:00"
    ends: str
    about: str = ""  # such as "Science, room 12"
    routine: str = ""  # what to offer when it begins

    def __str__(self) -> str:
        return f"{self.class_name}, {self.about}" if self.about else self.class_name


@dataclass(frozen=True)
class Meeting:
    """A lesson on one day."""

    lesson: Lesson
    begins: datetime
    ends: datetime


class Timetable:
    def __init__(self, database: Database, clock: Callable[[], datetime] = datetime.now) -> None:
        self._shelf = Shelf(database, TIMETABLE, Lesson)
        self._clock = clock
        self._offered = clock()  # Lessons that began before this are not offered anymore.

    def do(self, what: str, said: Value | None) -> str:
        if not self._shelf.all():
            raise ActionError(_EMPTY)
        now = self._clock()
        if what == "today":
            return self._tell(now.date(), "today")
        if what == "day":
            when, rest = find_when(str(said), now)
            if when is None or when.repeat or rest:
                raise ActionError("Say a day, such as “tomorrow” or “on Monday”.")
            return self._tell(when.at.date(), say_when(when, now).partition(" at ")[0])
        current = self._now()
        if what == "now" and current:
            return f"{current.lesson}, until {say_time(current.ends)}."
        following = self._next()
        if following is None:  # Every lesson is over by now, but comes again in a week.
            raise ActionError(_EMPTY)
        pause = following.begins - now
        soon = f", in {say_duration(60 * _minutes(pause))}" if pause < _SOON else ""
        text = f"{following.lesson}, {say_when(When(following.begins), now)}{soon}."
        return (
            f"You have no class right now. Next is {text}" if what == "now" else f"Next is {text}"
        )

    def meant(self) -> tuple[str, datetime] | None:
        """The class that is meant when nobody says which one, and since when it is.

        That is the one of the lesson that is on, about to begin, or the last one that was.
        """
        now = self._clock()
        begun = [m for m in self._meetings(now, range(-_WEEK, 1)) if m.begins <= now]
        last = max(begun, key=lambda meeting: meeting.begins, default=None)
        following = self._next()
        is_free = last is None or last.ends <= now
        if following and is_free and following.begins - _EARLY <= now:
            early = following.begins - _EARLY
            return following.lesson.class_name, max(early, last.ends) if last else early
        return (last.lesson.class_name, last.begins) if last else None

    def due(self) -> Lesson | None:
        """A lesson that begins now and has something to offer. Each time only once."""
        now, before = self._clock(), self._offered
        if before <= now < before + _LOOK_EVERY:
            return None
        self._offered = now
        for meeting in self._meetings(now, [0]):
            since = max(before, now - _OFFERS_FOR)
            if meeting.lesson.routine and since < meeting.begins <= now:
                return meeting.lesson
        return None

    def today(self) -> list[str]:
        """What is still to come today, for the daily briefing."""
        now = self._clock()
        return [_at(m) for m in self._meetings(now, [0]) if m.begins > now]

    def _now(self) -> Meeting | None:
        now = self._clock()
        return next((m for m in self._meetings(now, [0]) if m.begins <= now < m.ends), None)

    def _next(self) -> Meeting | None:
        now = self._clock()
        return next((m for m in self._meetings(now, range(_WEEK + 1)) if m.begins > now), None)

    def _tell(self, day: date, name: str) -> str:
        found = [_at(meeting) for meeting in _on(day, self._shelf.all())]
        if not found:
            return f"You have no classes {name}."
        *others, last = found
        text = f"{'; '.join(others)}; and {last}" if others else last
        return f"You have {len(found)} class{'es' if others else ''} {name}: {text}."

    def _meetings(self, now: datetime, days: Iterable[int]) -> list[Meeting]:
        """In order of time, on these days counted from today."""
        lessons = self._shelf.all()
        return [m for i in days for m in _on(now.date() + timedelta(days=i), lessons)]


def rename(database: Database, what: str, old: str, new: str) -> None:
    """Follow a new name. `what` has it: "class_name" or "routine"."""
    shelf = Shelf(database, TIMETABLE, Lesson)
    for entry in shelf.all():
        if getattr(entry.value, what) == old:
            shelf.put(entry.number, replace(entry.value, **{what: new}))


def overlapping(lesson: Lesson, others: Iterable[Lesson]) -> Lesson | None:
    """One of the others that is on at the same time."""
    return next(
        (
            other
            for other in others
            if set(other.days) & set(lesson.days)
            and other.begins < lesson.ends
            and lesson.begins < other.ends
        ),
        None,
    )


def _on(day: date, lessons: Iterable[Entry[Lesson]]) -> list[Meeting]:
    today = [e.value for e in lessons if str(day.weekday()) in e.value.days]
    meetings = [
        Meeting(lesson, *(datetime.combine(day, _time(at)) for at in (lesson.begins, lesson.ends)))
        for lesson in today
    ]
    return sorted(meetings, key=lambda meeting: meeting.begins)


def _time(text: str) -> time:
    return time.fromisoformat(text)


def _at(meeting: Meeting) -> str:
    return f"{meeting.lesson} at {say_time(meeting.begins)}"


def _minutes(length: timedelta) -> int:
    return max(1, round(length.total_seconds() / 60))
