"""What an action wants to be seen. The window draws it, and the terminal writes it down."""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

Box = tuple[int, int, int, int]  # x, y, width, height on the screen


@dataclass(frozen=True)
class Mark:
    label: str
    box: Box
    name: str = ""


@dataclass(frozen=True)
class Marks:
    """Numbers on the screen, over what can be clicked. None of them takes the old ones away."""

    marks: tuple[Mark, ...] = ()
    is_grid: bool = False


@dataclass(frozen=True)
class Board:
    """Large words for everyone in the room, in two columns. Without rows it goes away."""

    title: str = ""
    rows: tuple[tuple[str, str], ...] = ()
    seconds: int = 0  # how long it stays, or 0 until somebody closes it
    columns: int = 1  # in which the rows continue, for a long list


@dataclass(frozen=True)
class Countdown:
    """The time that is left, for everyone in the room. Without an end it goes away."""

    ends: float | None = None  # as time.monotonic() counts
    name: str = ""  # what the time is for, such as "group work"
    then: str = ""  # what comes after it
    warn_before: int = 0  # seconds; from then on it looks different
    is_small: bool = False


@dataclass(frozen=True)
class NoiseMeter:
    """How loud the room is. The window measures it by itself, and nothing but the loudness."""

    is_shown: bool = True


@dataclass(frozen=True)
class Caption:
    """What the teacher says, for everyone to read."""

    text: str = ""
    is_finished: bool = True  # An unfinished sentence is replaced by the next caption.
    is_over: bool = False  # Nothing more comes.


Shown = Marks | Board | Countdown | NoiseMeter | Caption
Show = Callable[[Shown], None]


def clock_face(seconds: float) -> str:
    """ "4:05", or "1:04:05" with hours. It only shows zero when the time is really over."""
    minutes, rest = divmod(max(0, math.ceil(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}"


def as_text(shown: Shown) -> str:
    """The same for a terminal."""
    if isinstance(shown, Marks):
        named = [f"{mark.label} {mark.name}".strip() for mark in shown.marks]
        return "A grid of numbers." if shown.is_grid else "  ".join(named)
    if isinstance(shown, Countdown):
        left = "" if shown.ends is None else clock_face(shown.ends - time.monotonic())
        return " ".join(filter(None, (left, shown.name)))
    if isinstance(shown, NoiseMeter):
        return "Only the window can show how loud it is." if shown.is_shown else ""
    if isinstance(shown, Caption):
        return shown.text if shown.is_finished else ""
    return "\n".join([shown.title, *("  ".join(filter(None, row)) for row in shown.rows)]).strip()
