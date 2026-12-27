"""Clicking by voice. What can be clicked gets a number, or is called by its name.

The accessibility service of the desktop knows the name and the place of every button and field,
because people who cannot see the screen depend on it. A grid of numbers does without it, for
windows that tell nothing.
"""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from math import dist
from pathlib import Path

from rapidfuzz.fuzz import ratio

from voiceassist.actions.desktop import Desktop, Window
from voiceassist.actions.display import Box, Mark, Marks, Show
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.windows import Windows
from voiceassist.core.text import sound_key, words
from voiceassist.system import SYSTEM_PYTHON, run_tool

_READER = Path(__file__).parents[1] / "helpers" / "accessibility.py"
_READING_SECONDS = 4
_OFF = "Turn on “Click by voice” in Settings first."
_BUTTONS = {"left": (1, 1), "double": (1, 2), "right": (3, 1)}  # which button, and how often
_COARSE, _FINE = (10, 6), (5, 4)  # columns and rows of the grid, and inside one of its cells
_STEP = 40  # pixels
_DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
_SAME_PLACE = 4  # pixels between the middles of two things
_ROW = 16  # pixels; what is this close in height is read from left to right
_MOVED = 150  # pixels; something without a name is not the same one if it is further away
_GOOD_ENOUGH = 0.72
_AS_GOOD = 0.02
# These words cannot be taken back once the button is pressed.
_RISKY = (
    {"send", "submit", "pay", "buy", "order", "purchase", "checkout", "donate", "transfer"}
    | {"delete", "remove", "erase", "discard", "uninstall", "empty", "reset", "format"}
    | {"post", "publish", "confirm", "unsubscribe"}
)
_RISKY_LINK_WORDS = 3  # "Delete account" is a button in disguise, a headline is not.
# What people call a thing, and what it may be.
_CALLED = {
    "button": ("button",),
    "link": ("link",),
    "field": ("field", "password", "list"),
    "box": ("field", "password", "list", "checkbox"),
    "checkbox": ("checkbox",),
    "option": ("choice", "item", "menu item"),
    "menu": ("menu", "list", "button"),
    "tab": ("tab", "link", "button"),
    "icon": ("button", "item"),
}
_AROUND_A_NAME = {"the", "on", "called", "named", "that", "says", "to", "a", "an", "text", "input"}


@dataclass(frozen=True)
class Thing:
    """Something in a window that can be clicked."""

    name: str
    kind: str  # as in helpers/accessibility.py, or "cell" for a part of the grid
    box: Box
    is_focused: bool = False

    @property
    def middle(self) -> tuple[int, int]:
        x, y, width, height = self.box
        return x + width // 2, y + height // 2

    @property
    def is_risky(self) -> bool:
        name = words(self.name)
        acts = self.kind in ("button", "menu item") or (
            self.kind == "link" and len(name) <= _RISKY_LINK_WORDS
        )
        return acts and not _RISKY.isdisjoint(name)

    def holds(self, x: int, y: int) -> bool:
        left, top, width, height = self.box
        return left <= x < left + width and top <= y < top + height


class Screen:
    """Finds and clicks what is in the window that was used last. `show` draws the numbers."""

    def __init__(
        self, desktop: Desktop, windows: Windows, show: Show, may_click: Callable[[], bool]
    ) -> None:
        self._desktop = desktop
        self._windows = windows
        self._show = show
        self._may_click = may_click
        self._numbered: list[Thing] = []
        self._window: Window | None = None  # what the numbers belong to

    def do(self, what: str, said: int | str | None) -> str:
        """`what` is numbers, grid, zoom or hide, or one of the ways to click. Then `said` is a
        number, a name, or nothing for the place where the mouse is."""
        if not self._may_click():
            raise ActionError(_OFF)
        match what:
            case "numbers":
                self._number(self._read_or_explain())
            case "grid":
                self._draw_grid((0, 0, *self._desktop.screen()), *_COARSE)
            case "zoom":
                self._zoom(int(said or 0))
            case "hide":
                self.hide()
            case _:
                return self._click_on(said, what)
        return ""

    def move(self, direction: str, pixels: int | None) -> str:
        x, y = self._desktop.pointer()
        right, down = _DIRECTIONS[direction]
        step = pixels or _STEP
        self._desktop.move(x + right * step, y + down * step)
        return ""

    @property
    def shows_numbers(self) -> bool:
        return bool(self._numbered)

    def hide(self) -> None:
        if self._numbered:
            self._numbered, self._window = [], None
            self._show(Marks())

    def focused(self) -> str:
        """The kind of field that the cursor is in, or "" if that cannot be seen."""
        if not self._may_click():
            return ""
        return next((thing.kind for thing in self._read() if thing.is_focused), "")

    # --- Finding ----------------------------------------------------------------------------

    def _read(self) -> list[Thing]:
        window = self._desktop.focus()
        found = run_tool(
            *(SYSTEM_PYTHON, "-I", str(_READER), "things", str(window.process)),
            seconds=_READING_SECONDS,
        )
        try:
            things = [Thing(**{**t, "box": tuple(t["box"])}) for t in json.loads(found or "[]")]
        except (ValueError, TypeError, KeyError):
            return []
        return sorted(_useful(things), key=lambda t: (round(t.middle[1] / _ROW), t.box[0]))

    def _read_or_explain(self) -> list[Thing]:
        if things := self._read():
            return things
        if self._windows.is_browser(self._desktop.current()):
            raise ActionError(
                "I can't read this page yet. Say “restart the browser”, or “show grid”."
            )
        raise ActionError("I can't read this window. Say “show grid” instead.")

    def _named(self, said: str) -> Thing:
        """What has this name. If there are several of them, they get numbers."""
        things = self._read_or_explain()
        spoken = [word for word in words(said) if word not in _AROUND_A_NAME]
        kinds = _CALLED.get(spoken[-1], ()) if spoken else ()
        wanted = " ".join(spoken[:-1] if kinds else spoken)
        right_kind = [thing for thing in things if thing.kind in kinds]
        if kinds and not wanted:  # "the button"
            found = right_kind
        else:
            # A button may also be called "Search box", so the whole name counts as well.
            found = _best(right_kind, wanted) if kinds else []
            found = found or _best(things, " ".join(spoken)) or _best(things, wanted)
        if not found:
            raise ActionError(f"I don't see “{said}” here.")
        if len(found) > 1:
            self._number(found)
            raise ActionError(f"There are {len(found)} of them. Say “click” and a number.")
        return found[0]

    def _find_again(self, thing: Thing) -> Thing:
        """Where it is now. The page may have moved since the numbers were drawn."""
        same = [t for t in self._read() if (t.name, t.kind) == (thing.name, thing.kind)]
        now = min(same, key=lambda t: dist(t.middle, thing.middle), default=None)
        if now is None or (not now.name and dist(now.middle, thing.middle) > _MOVED):
            self.hide()
            raise ActionError("That isn't there any more. Say “show numbers” again.")
        return now

    # --- Numbers ----------------------------------------------------------------------------

    def _number(self, things: list[Thing], is_grid: bool = False) -> None:
        self._numbered, self._window = things, self._desktop.current()
        marks = (Mark(str(i), t.box, t.name) for i, t in enumerate(things, start=1))
        self._show(Marks(tuple(marks), is_grid))

    def _draw_grid(self, area: Box, columns: int, rows: int) -> None:
        left, top, width, height = area
        xs = [left + width * i // columns for i in range(columns + 1)]
        ys = [top + height * i // rows for i in range(rows + 1)]
        cells = [
            Thing("", "cell", (xs[x], ys[y], xs[x + 1] - xs[x], ys[y + 1] - ys[y]))
            for y in range(rows)
            for x in range(columns)
        ]
        self._number(cells, is_grid=True)

    def _zoom(self, number: int) -> None:
        cell = self._numbered_as(number)
        if cell.kind != "cell":
            raise ActionError("Say “show grid” first.")
        self._draw_grid(cell.box, *_FINE)

    def _numbered_as(self, number: int) -> Thing:
        if not self._numbered:
            raise ActionError("Say “show numbers” first.")
        if not 1 <= number <= len(self._numbered):
            raise ActionError(f"There is no number {number}.")
        return self._numbered[number - 1]

    # --- Clicking ---------------------------------------------------------------------------

    def _click_on(self, said: int | str | None, how: str) -> str:
        if isinstance(said, str):
            thing = self._named(said)
        elif said is None:
            thing = Thing("", "cell", (*self._desktop.pointer(), 1, 1))
        else:
            thing = self._numbered_as(said)
            if self._window:
                self._desktop.focus(self._window)
            if thing.kind != "cell":
                thing = self._find_again(thing)
        if how in ("left", "double") and (risky := self._risk_of(thing)):
            question = f"Should I click “{risky.name}”?"
            raise NeedsYes(question, lambda: self._click(self._find_again(risky), how))
        return self._click(thing, how)

    def _risk_of(self, thing: Thing) -> Thing | None:
        """The button that this would press, if that cannot be taken back."""
        if thing.kind == "cell":
            under = [t for t in self._read() if t.holds(*thing.middle)]
            thing = min(under, key=lambda t: t.box[2] * t.box[3], default=thing)
        return thing if thing.is_risky else None

    def _click(self, thing: Thing, how: str) -> str:
        self.hide()
        self._desktop.move(*thing.middle)
        if how != "hover":
            self._desktop.click(*_BUTTONS[how])
        return ""


def _useful(things: Iterable[Thing]) -> list[Thing]:
    """Without what only repeats something else, or cannot be told apart from what is around it."""
    kept: list[Thing] = []
    for thing in things:
        is_decoration = not thing.name and thing.kind in ("item", "menu")
        if is_decoration or thing.name.endswith("-symbolic"):
            continue
        if not any(_is_the_same(thing, other) for other in kept):
            kept.append(thing)
    return kept


def _is_the_same(thing: Thing, other: Thing) -> bool:
    if thing.kind == "menu item" and other.kind == "list":  # what a closed list shows
        return other.holds(*thing.middle)
    return dist(thing.middle, other.middle) <= _SAME_PLACE


def _best(things: list[Thing], wanted: str) -> list[Thing]:
    scores = [(_likeness(wanted, " ".join(words(thing.name))), thing) for thing in things]
    best = max((score for score, _ in scores), default=0)
    return [t for score, t in scores if score >= max(_GOOD_ENOUGH, best - _AS_GOOD)]


def _likeness(wanted: str, name: str) -> float:
    said, has = wanted.split(), name.split()
    if not said or not has:
        return 0
    if said == has:
        return 1
    if has[: len(said)] == said:
        return 0.95
    if set(said) <= set(has):
        return 0.9
    return 0.85 * max(ratio(wanted, name), 0.95 * ratio(sound_key(wanted), sound_key(name))) / 100
