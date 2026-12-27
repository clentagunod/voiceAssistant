"""What an action wants to be seen. The window draws it, and the terminal writes it down."""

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


Shown = Marks | Board
Show = Callable[[Shown], None]


def as_text(shown: Shown) -> str:
    """The same for a terminal."""
    if isinstance(shown, Marks):
        named = [f"{mark.label} {mark.name}".strip() for mark in shown.marks]
        return "A grid of numbers." if shown.is_grid else "  ".join(named)
    return "\n".join([shown.title, *("  ".join(filter(None, row)) for row in shown.rows)]).strip()
