"""Reminders and alarms. They only come while the app is running, asleep or not."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from voiceassist.actions.errors import ActionError
from voiceassist.core.dates import When, find_when, next_time, say_time, say_when
from voiceassist.core.numbers import Value
from voiceassist.storage.shelf import Shelf

REMINDERS = "reminder"  # the shelf in the database
_NO_TIME = "Say when as well, such as “at 3 PM” or “in 20 minutes”."
_OVER = "That time is over already."
_MOST_READ = 5
_SNOOZE_SECONDS = 600
_LATE = timedelta(minutes=2)  # The app was not running at that time.
_RING_AGAIN = timedelta(seconds=15)
_RINGS_FOR = timedelta(minutes=5)


@dataclass(frozen=True)
class Reminder:
    text: str
    at: str  # the next time, such as "2026-12-27T15:00:00"
    repeat: str = ""  # see core/dates.py
    is_alarm: bool = False  # It goes on until somebody stops it.

    @property
    def when(self) -> When:
        return When(datetime.fromisoformat(self.at), self.repeat)


def reminder(text: str, when: When, is_alarm: bool = False) -> Reminder:
    return Reminder(text, when.at.isoformat(timespec="seconds"), when.repeat, is_alarm)


class Reminders:
    def __init__(
        self, shelf: Shelf[Reminder], clock: Callable[[], datetime] = datetime.now
    ) -> None:
        self._shelf = shelf
        self._clock = clock
        self._next: datetime | None = None  # Looking into the database all the time costs power.
        self._last: Reminder | None = None  # for "remind me again"
        self._ringing: Reminder | None = None
        self._ring_at = self._ring_until = datetime.min
        self.reload()

    def reload(self) -> None:
        self._next = min((entry.value.when.at for entry in self._shelf.all()), default=None)

    @property
    def is_ringing(self) -> bool:
        return self._ringing is not None

    @property
    def can_repeat(self) -> bool:
        """Whether there was a reminder since the start."""
        return self._last is not None

    def do(self, what: str, said: Value | None) -> str:
        match what:
            case "add" | "alarm":
                return self._add(str(said), what == "alarm")
            case "again":
                return self._again(int(said or _SNOOZE_SECONDS))
            case "remove":
                if not self._shelf.remove(int(said or 0)):
                    raise ActionError(f"There is no reminder {said}.")
                self.reload()
                return f"Reminder {said} is gone."
        return self._list()

    def stop_ringing(self) -> bool:
        """True if an alarm was ringing."""
        was_ringing, self._ringing = self.is_ringing, None
        return was_ringing

    def due(self) -> str:
        """What has to be said now, or ""."""
        now = self._clock()
        if self._ringing:
            if now >= self._ring_until:
                self._ringing = None
            elif now >= self._ring_at:
                self._ring_at = now + _RING_AGAIN
                return _alarm(self._ringing, now)
        if self._next is None or now < self._next:
            return ""
        texts = [self._take(e.number, e.value, now) for e in self._shelf.all()]
        self.reload()
        return " ".join(filter(None, texts))

    def today(self) -> list[str]:
        """What is still to come today, for the daily briefing."""
        now = self._clock()
        due = sorted((e.value for e in self._shelf.all()), key=lambda reminder: reminder.at)
        return [
            f"at {say_time(r.when.at)}, {r.text}" for r in due if r.when.at.date() == now.date()
        ]

    def _add(self, said: str, is_alarm: bool) -> str:
        now = self._clock()
        when, text = find_when(said, now)
        if when is None and is_alarm:
            when, text = find_when(f"at {said}", now)  # "wake me up 6:30"
        if when is None:
            raise ActionError(_NO_TIME)
        if when.at <= now:
            raise ActionError(_OVER)
        text = text or ("Alarm" if is_alarm else "Reminder")
        self._shelf.add(reminder(text, when, is_alarm))
        self.reload()
        what = "The alarm rings" if is_alarm else "I'll remind you"
        about = "" if text in ("Alarm", "Reminder") else f": {text}"
        return f"{what} {say_when(when, now)}{about}."

    def _again(self, seconds: int) -> str:
        if self._last is None:
            raise ActionError("There was no reminder yet.")
        self._ringing = None
        now = self._clock()
        when = When(now + timedelta(seconds=seconds))
        self._shelf.add(reminder(self._last.text, when, self._last.is_alarm))
        self.reload()
        return f"I'll remind you again {say_when(when, now)}."

    def _list(self) -> str:
        now, entries = self._clock(), self._shelf.all()
        if not entries:
            return "You have no reminders."
        texts = [
            f"{entry.number}: {say_when(entry.value.when, now)}, {entry.value.text}."
            for entry in entries[:_MOST_READ]
        ]
        more = len(entries) - _MOST_READ
        rest = f" And {more} more on the Organizer page." if more > 0 else ""
        return f"Your reminders. {' '.join(texts)}{rest}"

    def _take(self, number: int, due: Reminder, now: datetime) -> str:
        """What to say if this one is due. It is gone after that, or moves to its next time."""
        when = due.when
        if when.at > now:
            return ""
        if due.repeat:
            self._shelf.put(number, reminder(due.text, next_time(when, now), due.is_alarm))
            if when.at.date() < now.date():
                return ""  # Yesterday's attendance is no use today.
        else:
            self._shelf.remove(number)
        self._last = replace(due, repeat="")
        if now - when.at > _LATE:
            return f"This was for {say_when(When(when.at), now)}: {due.text}."
        if due.is_alarm:
            self._ringing = due
            self._ring_at, self._ring_until = now + _RING_AGAIN, now + _RINGS_FOR
            return _alarm(due, now)
        return f"Reminder: {due.text}."


def _alarm(alarm: Reminder, now: datetime) -> str:
    about = "" if alarm.text == "Alarm" else f" {alarm.text}."
    return f"Alarm! It is {now:%-I:%M %p}.{about}"
