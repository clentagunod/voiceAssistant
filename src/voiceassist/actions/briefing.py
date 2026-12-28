"""The daily briefing: "Good morning" is answered with what matters today."""

from collections.abc import Sequence
from datetime import datetime

from voiceassist.core.dates import say_time

_MOST_READ = 4  # of each kind


def briefing(
    now: datetime,
    battery: str,
    reminders: Sequence[str],
    to_do: Sequence[str],
    learned: str = "",
    classes: Sequence[str] = (),
) -> str:
    """`battery` and `learned` are sentences, or "" without a battery or anything new."""
    part = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
    sentences = [
        f"Good {part}. Today is {now:%A, %B %-d}, and it is {say_time(now)}.",
        battery,
        _list("class", "today", classes),
        _list("reminder", "for today", reminders) or "No more reminders for today.",
        _list("thing", "on your list", to_do) or "There is nothing on your list.",
        learned,
    ]
    return " ".join(filter(None, sentences))


def _list(name: str, where: str, things: Sequence[str]) -> str:
    if not things:
        return ""
    plural = "es" if name.endswith("s") else "s"
    count = f"{len(things)} {name}{'' if len(things) == 1 else plural}"
    more = f", and {len(things) - _MOST_READ} more" if len(things) > _MOST_READ else ""
    return f"You have {count} {where}: {'; '.join(things[:_MOST_READ])}{more}."
