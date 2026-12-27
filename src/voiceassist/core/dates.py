"""When something should happen, the way people say it: "every weekday at 7", "in 20 minutes"."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from voiceassist.core.numbers import duration_at, number_at, ordinal_at, say_duration
from voiceassist.core.text import words

_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_HALF_OF_THE_DAY = re.compile(r"(\d)\s*([ap])\.?\s?m\b\.?", re.IGNORECASE)  # "3 p.m." is "3 pm"
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august") + (
    "september",
    "october",
    "november",
    "december",
)
EVERY_DAY, SCHOOL_DAYS = "0123456", "01234"  # weekdays, counted from Monday
_EVERY = {"every", "each"}
_BEFORE_A_TIME = {"at", "by", "around", "for"}
_BEFORE_A_DAY = {"on", "this", "next", "coming"}
_AFTER_A_TIME = {"am", "pm", "in", "every", "each", "on", "to", "today", "tomorrow", "tonight"}
# The hour if only a part of the day was said, and whether it is after noon.
_PARTS = {
    "morning": (8, False),
    "afternoon": (14, True),
    "evening": (18, True),
    "night": (20, True),
    "tonight": (20, True),
}
_USUAL_HOUR = 8  # for "tomorrow"
_FIRST_HOUR, _NOON = 7, 12  # "at 7" is in the morning, and "at 3" is in the afternoon
_SHORTEST_REPEAT = 5 * 60
_CONNECTORS = {"to", "that", "about", "of", "for", "and"}
# For the time that is over: "from last week", "in the past 3 days".
_BEFORE_THE_PAST = {"from", "in", "on", "of", "during", "since", "the", "this", "within", "over"}
_PAST = {"last", "past", "previous"}
_FEW = {"few": 3, "couple": 2}
_DAYS_IN = {"hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}
_FIRST_YEAR = 1990
_A_MOMENT = timedelta(minutes=1)  # so that "today" includes right now


@dataclass(frozen=True)
class When:
    at: datetime
    repeat: str = ""  # weekdays such as "024", or "+1800" for every so many seconds


def find_when(text: str, now: datetime) -> tuple[When | None, str]:
    """The time in a sentence, and what is left of it: "submit the grades"."""
    found = _Reader(_HALF_OF_THE_DAY.sub(r"\1 \2m", text), now)
    return found.when(), found.rest()


@dataclass(frozen=True)
class Span:
    """A time that is over, from its start until just before its end."""

    start: datetime
    end: datetime

    def __contains__(self, at: datetime) -> bool:
        return self.start <= at < self.end


def find_past(text: str, now: datetime) -> tuple[Span | None, str]:
    """The time in "my photos from last week", and the other words."""
    said = words(text)
    for at in range(len(said)):
        if not (found := _past_at(said, at, now)):
            continue
        span, end = found
        start = at
        while start and said[start - 1] in _BEFORE_THE_PAST:
            start -= 1
        if "since" in said[start:at]:
            span = Span(span.start, now + _A_MOMENT)
        return span, " ".join([*said[:start], *said[end:]])
    return None, " ".join(said)


def _past_at(said: list[str], at: int, now: datetime) -> tuple[Span, int] | None:
    """The time that begins with this word, and the place after it."""

    def word(place: int) -> str:
        return said[place] if 0 <= place < len(said) else ""

    today = datetime.combine(now.date(), time())
    soon = now + _A_MOMENT
    first, second = word(at), word(at + 1)
    if first == "today":
        return Span(today, soon), at + 1
    if first == "yesterday":
        return Span(today - timedelta(days=1), today), at + 1
    if first in _WEEKDAYS or (first in _PAST and second in _WEEKDAYS):
        end = at + 1 + (first in _PAST)
        ago = (today.weekday() - _WEEKDAYS.index(word(end - 1))) % 7 or 7 * (first in _PAST)
        day = today - timedelta(days=ago)
        return Span(day, min(day + timedelta(days=1), soon)), end
    if first in {"this", *_PAST} and second in ("week", "month", "year"):
        start = _beginning(second, today)
        if first == "this":
            return Span(start, soon), at + 2
        if first == "past":
            return Span(now - timedelta(days=_DAYS_IN[second]), soon), at + 2
        return Span(_beginning(second, start - timedelta(days=1)), start), at + 2
    number = at + (first in _PAST)
    amount, unit = number_at(said, number) or (0, number)
    if word(number) in _FEW or word(number + 1) in _FEW:  # "the last few days", "a couple of days"
        unit = number + 1 + (word(number) not in _FEW)
        amount, unit = _FEW[word(unit - 1)], unit + (word(unit) == "of")
    elif word(number) in ("a", "an"):
        amount, unit = 1, number + 1
    size = _DAYS_IN.get(word(unit).removesuffix("s"))
    if amount and size and first in _PAST:
        return Span(now - timedelta(days=amount * size), soon), unit + 1
    if amount and size and word(unit + 1) == "ago":
        day = today - timedelta(days=round(amount * size))
        return Span(day, min(day + timedelta(days=max(1, size)), soon)), unit + 2
    return _named_time(said, at, now)


def _named_time(said: list[str], at: int, now: datetime) -> tuple[Span, int] | None:
    """A date such as "December 5th", a month such as "June 2025", or a year."""

    def word(place: int) -> str:
        return said[place] if 0 <= place < len(said) else ""

    is_certain = word(at - 1) in _BEFORE_THE_PAST | _PAST
    day = ordinal_at(said, at)
    if day:  # "the 5th of December"
        at = day[1] + (word(day[1]) == "of")
    if word(at) in _MONTHS:
        month, end = _MONTHS.index(word(at)) + 1, at + 1
        number = None if day else _number_at(said, end)
        if number and number[0] <= 31:
            day, end = number, number[1]
        year = now.year - ((month, day[0] if day else 1) > (now.month, now.day))
        if _is_year(word(end), now):
            year, end = int(word(end)), end + 1
        elif not (day or is_certain):
            return None  # "It may be in there."
        try:
            start = datetime(year, month, day[0] if day else 1)
        except ValueError:  # "February 30"
            return None
        after = start + timedelta(days=1 if day else 32)
        return Span(start, after if day else _beginning("month", after)), end
    if _is_year(word(at), now) and is_certain:
        return Span(datetime(int(word(at)), 1, 1), datetime(int(word(at)) + 1, 1, 1)), at + 1
    return None


def _number_at(said: list[str], at: int) -> tuple[int, int] | None:
    """ "5" or "5th", and the place after it."""
    return (ordinal_at(said, at) or number_at(said, at)) if at < len(said) else None


def _is_year(word: str, now: datetime) -> bool:
    return word.isdecimal() and word.isascii() and _FIRST_YEAR <= int(word) <= now.year


def _beginning(unit: str, day: datetime) -> datetime:
    """Of the week, the month or the year with this day."""
    if unit == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if unit == "month" else day.replace(month=1, day=1)


def next_time(when: When, now: datetime) -> When:
    """When it happens again. Only for something that repeats."""
    at = when.at
    if when.repeat.startswith("+"):
        step = timedelta(seconds=int(when.repeat))
        at += step * max(1, (now - at) // step + 1)
    else:
        while at <= now or str(at.weekday()) not in when.repeat:
            at += timedelta(days=1)
    return When(at, when.repeat)


def say_when(when: When, now: datetime) -> str:
    """ "tomorrow at 7:30 AM" or "every weekday at 7 AM"."""
    if when.repeat.startswith("+"):
        pause = say_duration(int(when.repeat))
        return f"every {pause if ' and ' in pause else pause.removeprefix('1 ')}"
    clock = f"at {say_time(when.at)}"
    if when.repeat:
        return f"every {_say_days(when.repeat)} {clock}"
    days = (when.at.date() - now.date()).days
    if days in (0, 1):
        return f"{('today', 'tomorrow')[days]} {clock}"
    return f"on {when.at:%A}{f', {when.at:%B %-d},' if not 0 < days < 7 else ''} {clock}"


def say_time(at: datetime) -> str:
    return f"{at:%-I:%M %p}".replace(":00", "")


def _say_days(repeat: str) -> str:
    if repeat in (EVERY_DAY, SCHOOL_DAYS):
        return "day" if repeat == EVERY_DAY else "weekday"
    *others, last = [_WEEKDAYS[int(day)].capitalize() for day in repeat]
    return f"{', '.join(others)} and {last}" if others else last


class _Reader:
    """Goes through a sentence once and picks up everything about time."""

    def __init__(self, text: str, now: datetime) -> None:
        self._text = text
        self._now = now
        self._places = list(_WORD.finditer(text))
        self._said = ["".join(words(place[0])) for place in self._places]
        self._used: set[int] = set()
        self._delay = 0
        self._repeat = ""
        self._day: date | None = None
        self._clock: tuple[int, int] | None = None
        self._is_late: bool | None = None  # after noon, if that was said
        self._part = ""
        at = 0
        while at < len(self._said):
            readers = self._read_repeat, self._read_delay, self._read_day, self._read_time
            end = next(filter(None, (read(at) for read in (*readers, self._read_part))), 0)
            self._used.update(range(at, end))
            at = max(end, at + 1)

    def rest(self) -> str:
        kept = ""
        for i, place in enumerate(self._places):
            if i in self._used:
                continue
            if kept:
                is_next = i - 1 not in self._used
                kept += self._text[self._places[i - 1].end() : place.start()] if is_next else " "
            elif self._said[i] in _CONNECTORS:
                continue
            kept += place[0]
        return kept

    def when(self) -> When | None:
        if self._delay:
            repeat = f"+{self._delay}" if self._repeat else ""
            return When(self._now + timedelta(seconds=self._delay), repeat)
        if self._clock is None and not (self._part or self._repeat or self._day):
            return None
        if self._clock is None and self._day == self._now.date() and not self._part:
            return None  # "Remind me today": but when?
        hour, minute = self._clock or (_PARTS.get(self._part, (_USUAL_HOUR,))[0], 0)
        if self._clock is None or hour == 0 or hour > _NOON:
            hours = [hour]
        elif self._is_late is not None:
            hours = [hour % 12 + 12 * self._is_late]
        elif self._repeat or self._day not in (None, self._now.date()):
            hours = [hour if hour >= _FIRST_HOUR else hour + 12]
        else:
            hours = [hour % 12, hour % 12 + 12]  # whichever comes next
        day = self._day or self._now.date()
        times = [datetime(day.year, day.month, day.day, h, minute) for h in hours]
        if self._repeat:
            before = When(times[0] - timedelta(days=1), self._repeat)
            return next_time(before, self._now)
        if self._day is None:
            times += [at + timedelta(days=1) for at in times]
        return When(next((at for at in times if at > self._now), times[-1]))

    # Each of these returns where the words about time end, or 0 if there are none.

    def _word(self, at: int) -> str:
        return self._said[at] if at < len(self._said) else ""

    def _read_repeat(self, at: int) -> int:
        word = self._word(at)
        if word == "daily":
            self._repeat = EVERY_DAY
            return at + 1
        if word == "on" and self._word(at + 1) == "weekdays":
            self._repeat = SCHOOL_DAYS
            return at + 2
        if word not in _EVERY:
            return 0
        after, second = self._word(at + 1), self._word(at + 2)
        if found := duration_at(self._said, at + 1) or duration_at(["1", *self._said[at + 1 :]], 0):
            has_number = bool(duration_at(self._said, at + 1))
            self._delay, self._repeat = max(_SHORTEST_REPEAT, found[0]), "+"
            return found[1] if has_number else at + found[1]
        if after in ("day", *_PARTS):
            self._repeat = EVERY_DAY
            self._note_part(after)
            return at + 2
        if after == "weekday" or (after in ("school", "work", "working") and second == "day"):
            self._repeat = SCHOOL_DAYS
            return at + 2 + (after != "weekday")
        if after == "week":
            self._repeat = str(self._now.weekday())
            return at + 2
        days, end = set(), at + 1
        while (day := self._word(end)) in _WEEKDAYS:
            days.add(str(_WEEKDAYS.index(day)))
            end += 1
            if self._word(end) == "and" and self._word(end + 1) in _WEEKDAYS:
                end += 1
        self._repeat = "".join(sorted(days)) or self._repeat
        return end if days else 0

    def _read_delay(self, at: int) -> int:
        found = duration_at(self._said, at + 1) if self._word(at) == "in" else None
        if not found:
            return 0
        self._delay = found[0]
        return found[1]

    def _read_day(self, at: int) -> int:
        today = self._now.date()
        start = at + (self._word(at) in _BEFORE_A_DAY)
        word = self._word(start)
        if word in ("today", "tomorrow"):
            self._day = today + timedelta(days=word == "tomorrow")
            return start + 1
        if self._said[start : start + 4] == ["the", "day", "after", "tomorrow"]:
            self._day = today + timedelta(days=2)
            return start + 4
        if self._said[at : at + 2] == ["next", "week"]:
            self._day = today + timedelta(days=7)
            return at + 2
        if word.removesuffix("s") in _WEEKDAYS:
            weekday = _WEEKDAYS.index(word.removesuffix("s"))
            if word.endswith("s"):  # "on Mondays"
                self._repeat += str(weekday)
            else:
                self._day = today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)
            return start + 1
        return self._read_date(start, start > at)

    def _read_date(self, at: int, is_certain: bool) -> int:
        """ "January 5th", "the 5th of January", or "on the 5th"."""
        if self._word(at) in _MONTHS and (number := self._number(at + 1)):
            return self._choose_date(number[0], _MONTHS.index(self._word(at)) + 1, number[1])
        start = at + (self._word(at) == "the")
        if not (number := self._number(start)):
            return 0
        after = number[1] + (self._word(number[1]) == "of")
        if self._word(after) in _MONTHS:
            return self._choose_date(number[0], _MONTHS.index(self._word(after)) + 1, after + 1)
        if is_certain and start > at and ordinal_at(self._said, start):
            return self._choose_date(number[0], None, number[1])
        return 0

    def _number(self, at: int) -> tuple[int, int] | None:
        return _number_at(self._said, at)

    def _choose_date(self, day: int, month: int | None, end: int) -> int:
        """The next one that comes. 0 if there is no such date, as in "February 30"."""
        today = self._now.date()
        for months in range(48):  # A leap day may be four years away.
            years, before = divmod(today.month - 1 + months, 12)
            if month in (None, before + 1):
                try:
                    found = date(today.year + years, before + 1, day)
                except ValueError:
                    continue
                if found >= today:
                    self._day = found
                    return end
        return 0

    def _read_time(self, at: int) -> int:
        has_sign = self._word(at) in _BEFORE_A_TIME
        start = at + has_sign
        word = self._word(start)
        if word in ("noon", "midday", "midnight"):
            self._clock, self._is_late = (12, 0), word != "midnight"
            return start + 1
        if found := self._read_past_or_to(start):
            return found
        if not (hour := number_at(self._said, start)):
            return 0
        hour, end = hour
        minute, is_clear = 0, False
        if hour > 99 and has_sign and hour % 100 < 60:  # "at 730"
            hour, minute = divmod(hour, 100)
        elif after := number_at(self._said, end):
            between = self._text[self._places[end - 1].end() : self._places[end].start()]
            follower = self._word(after[1])
            is_minute = has_sign and after[0] >= 10 and (not follower or follower in _AFTER_A_TIME)
            if between in (":", ".") or is_minute:
                (minute, end), is_clear = after, True
        if self._word(end) in ("am", "pm"):
            self._is_late, is_clear, end = self._word(end) == "pm", True, end + 1
        elif self._word(end) == "oclock":
            is_clear, end = True, end + 1
        if not (has_sign or is_clear) or hour > 23 or minute > 59:
            return 0
        self._clock = hour, minute
        return end

    def _read_past_or_to(self, at: int) -> int:
        """ "half past seven" or "10 minutes to 8"."""
        at += self._said[at : at + 2] == ["a", "quarter"]
        minutes = {"half": 30, "quarter": 15}.get(self._word(at))
        end = at + 1
        if minutes is None:
            if not (number := number_at(self._said, at)):
                return 0
            minutes, end = number
            end += self._word(end) in ("minute", "minutes")
        way = self._word(end)
        hour = number_at(self._said, end + 1) if way in ("past", "after", "to") else None
        if not hour or not 1 <= hour[0] <= 12 or minutes > 59:
            return 0
        if way == "to":
            self._clock = (hour[0] - 2) % 12 + 1, 60 - minutes
        else:
            self._clock = hour[0], minutes
        end = hour[1]
        if self._word(end) in ("am", "pm"):
            self._is_late, end = self._word(end) == "pm", end + 1
        return end

    def _read_part(self, at: int) -> int:
        """ "in the morning", "this evening", "tonight", and the one in "tomorrow morning"."""
        word = self._word(at)
        start = at + 2 * (self._said[at : at + 2] == ["in", "the"]) + (word in ("this", "at"))
        part = self._word(start)
        is_about_time = start > at or part == "tonight" or at - 1 in self._used
        if part not in _PARTS or not is_about_time:
            return 0
        if word == "this" or part == "tonight":
            self._day = self._now.date()
        self._note_part(part)
        return start + 1

    def _note_part(self, part: str) -> None:
        if part in _PARTS:
            self._part, self._is_late = part, _PARTS[part][1]
