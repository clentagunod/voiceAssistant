"""Windows, keys and the mouse on an X11 desktop, through the libraries that every one of them has.

Everything acts on the window that was used last, and never on one of the assistant's own. So a
command that is typed into the assistant reaches the window behind it.
"""

import ctypes
import os
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p
from dataclasses import dataclass
from functools import cache
from types import SimpleNamespace

from voiceassist.actions.errors import ActionError
from voiceassist.system import wait_for

_UNAVAILABLE = "I can only do that on a desktop with X11."
_FOCUS_SECONDS = 1.5
_TILE_GAP = 1  # some programs round their size, so ask for one pixel less
_ALL_WORKSPACES = 0xFFFFFFFF
_BY_THE_USER = 2  # how a taskbar asks the window manager, which then never refuses
_REMOVE, _ADD = 0, 1
_TO_THE_ROOT = 0x180000  # SubstructureNotifyMask | SubstructureRedirectMask
_CLIENT_MESSAGE = 33
_NO_MAXIMIZE = "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ"
_CAPS_LOCK = 2
_CORE_KEYBOARD = 0x100
_WHEEL_UP, _WHEEL_DOWN = 4, 5
_KEY_SECONDS = 0.004  # slow enough for every program, and still 250 letters a second
_LEARN_SECONDS = 0.05  # for programs to notice that a key has a new letter
_PRIMARY = 1  # what X11 calls the text that is selected with the mouse
_NUMBERS_PER_PROGRAM = 21  # bits; the rest of a window's number tells which program it belongs to
_OFFICE = ("libreoffice", "soffice")

# What people call a key, and what X11 calls it. Letters, digits and F1 to F12 are the same.
_KEYS = {
    "ctrl": "Control_L",
    "shift": "Shift_L",
    "alt": "Alt_L",
    "super": "Super_L",
    "enter": "Return",
    "escape": "Escape",
    "tab": "Tab",
    "space": "space",
    "backspace": "BackSpace",
    "delete": "Delete",
    "insert": "Insert",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "Prior",
    "pagedown": "Next",
    "plus": "plus",
    "minus": "minus",
    "menu": "Menu",
}


@dataclass(frozen=True)
class Window:
    id: int
    kind: str  # what its program calls itself, such as "brave-browser"
    title: str
    process: int
    workspace: int
    is_minimized: bool
    box: tuple[int, int, int, int]  # x, y, width, height of what is inside its frame

    @property
    def is_office(self) -> bool:
        return self.kind.startswith(_OFFICE)


class Desktop:
    """Connects to the screen when it is first needed. Use each one from a single thread."""

    def __init__(self) -> None:
        self._display: int | None = None
        self._root = 0

    # --- Windows --------------------------------------------------------------------------

    def windows(self) -> list[Window]:
        """What a taskbar would show, the front one first."""
        self._connect()
        ids = self._numbers(self._root, "_NET_CLIENT_LIST_STACKING")
        # A window manager may leave out new windows until the order changes for the first time.
        ids += [id for id in self._numbers(self._root, "_NET_CLIENT_LIST") if id not in ids]
        hidden = self._atom("_NET_WM_STATE_SKIP_TASKBAR")
        listed = (id for id in reversed(ids) if hidden not in self._numbers(id, "_NET_WM_STATE"))
        found = map(self._describe, listed)
        return [window for window in found if window and window.process != os.getpid()]

    def current(self) -> Window:
        """The window in use, or the one that was used before the assistant's own."""
        active = self._active()
        # This may be a dialog, which a taskbar does not show.
        if active and (window := self._describe(active)) and window.process != os.getpid():
            return window
        here = self.workspace(), _ALL_WORKSPACES
        for window in self.windows():
            if window.workspace in here and not window.is_minimized:
                return window
        raise ActionError("No window is open.")

    def focus(self, window: Window | None = None) -> Window:
        """Bring a window to the front and wait until the keyboard belongs to it."""
        window = window or self.current()
        if self._active() != window.id:
            self._ask("_NET_ACTIVE_WINDOW", window.id, _BY_THE_USER)
            if not wait_for(lambda: self._active() == window.id, _FOCUS_SECONDS):
                raise ActionError("I couldn't switch to that window.")
        return window

    def close(self, window: Window) -> None:
        """Politely, so that a program can ask what to do with unsaved work."""
        self._ask("_NET_CLOSE_WINDOW", window.id, 0, _BY_THE_USER)

    def minimize(self, window: Window) -> None:
        _x11().XIconifyWindow(self._connect(), window.id, 0)
        self._sync()

    def maximize(self, window: Window) -> None:
        self._ask("_NET_WM_STATE", window.id, _ADD, *map(self._atom, _NO_MAXIMIZE), _BY_THE_USER)

    def restore(self, window: Window) -> None:
        """Neither filling the screen nor maximized."""
        full = self._atom("_NET_WM_STATE_FULLSCREEN")
        self._ask("_NET_WM_STATE", window.id, _REMOVE, full, 0, _BY_THE_USER)
        self._ask("_NET_WM_STATE", window.id, _REMOVE, *map(self._atom, _NO_MAXIMIZE), _BY_THE_USER)

    def fill_screen(self, window: Window) -> None:
        full = self._atom("_NET_WM_STATE_FULLSCREEN")
        self._ask("_NET_WM_STATE", window.id, _ADD, full, 0, _BY_THE_USER)

    def keep_on_top(self, window: Window, on: bool) -> None:
        above = self._atom("_NET_WM_STATE_ABOVE")
        self._ask("_NET_WM_STATE", window.id, _ADD if on else _REMOVE, above, 0, _BY_THE_USER)

    def tile(self, window: Window, side: str) -> None:
        """Let it take the left or right half of the screen, or its middle."""
        self.restore(window)
        # The work area is the screen without the panels: x, y, width, height for each workspace.
        areas = self._numbers(self._root, "_NET_WORKAREA") or [0, 0, *self.screen()]
        x, y, width, height = areas[:4]
        frame = self._numbers(window.id, "_NET_FRAME_EXTENTS") or [0, 0, 0, 0]
        half = width // 2
        if side == "center":
            x, width = x + width // 6, width * 2 // 3
            y, height = y + height // 8, height * 3 // 4
        else:
            x, width = x + (half if side == "right" else 0), half
        inside = width - frame[0] - frame[1] - _TILE_GAP, height - frame[2] - frame[3] - _TILE_GAP
        # Gravity 1 means that the place is that of the frame, and 0xF that all four are given.
        self._ask(
            "_NET_MOVERESIZE_WINDOW", window.id, 1 | 0xF << 8 | _BY_THE_USER << 12, x, y, *inside
        )

    def show_desktop(self, on: bool) -> None:
        self._connect()
        self._ask("_NET_SHOWING_DESKTOP", self._root, int(on))

    def workspace(self) -> int:
        """Counted from 0."""
        self._connect()
        return next(iter(self._numbers(self._root, "_NET_CURRENT_DESKTOP")), 0)

    def workspaces(self) -> int:
        self._connect()
        return next(iter(self._numbers(self._root, "_NET_NUMBER_OF_DESKTOPS")), 1)

    def go_to_workspace(self, number: int, window: Window | None = None) -> None:
        """Counted from 0. A window can be taken along."""
        self._connect()
        if window:
            self._ask("_NET_WM_DESKTOP", window.id, number, _BY_THE_USER)
        self._ask("_NET_CURRENT_DESKTOP", self._root, number)

    # --- Keys -----------------------------------------------------------------------------

    def press(self, keys: str) -> None:
        """Press keys in the window in use: "ctrl+shift+t", or several one after the other."""
        self.focus()
        for chord in keys.split():
            *held, last = [self._key(name) for name in chord.split("+")]
            for code, _ in held:
                self._press(code, True)
            self._tap(*last)
            for code, _ in reversed(held):
                self._press(code, False)
            self._sync()
            time.sleep(_KEY_SECONDS)

    def write(self, text: str) -> None:
        """Type into the window in use. Letters that this keyboard lacks work as well."""
        self.focus()
        letters = self._letters()
        with self._no_caps_lock():
            for symbol in map(_symbol, text):
                if symbol in letters:
                    self._tap(*letters[symbol])
                    self._sync()
                else:
                    self._borrow_a_key(symbol)
                time.sleep(_KEY_SECONDS)

    def has_selection(self, window: Window) -> bool:
        """Whether the text that was selected last belongs to this window's program."""
        owner = _x11().XGetSelectionOwner(self._connect(), _PRIMARY)
        return bool(owner) and owner >> _NUMBERS_PER_PROGRAM == window.id >> _NUMBERS_PER_PROGRAM

    # --- The mouse --------------------------------------------------------------------------

    def screen(self) -> tuple[int, int]:
        """Its width and height."""
        return self._place(self._connect() and self._root)[2:]

    def pointer(self) -> tuple[int, int]:
        display = self._connect()
        window, x, y, mask = c_ulong(), c_int(), c_int(), c_uint()
        _x11().XQueryPointer(
            *(display, self._root, byref(window), byref(window), byref(x), byref(y)),
            *(byref(c_int()), byref(c_int()), byref(mask)),
        )
        return x.value, y.value

    def move(self, x: int, y: int) -> None:
        width, height = self.screen()
        x, y = min(max(0, x), width - 1), min(max(0, y), height - 1)
        _xtest().XTestFakeMotionEvent(self._display, -1, x, y, 0)
        self._sync()

    def click(self, button: int = 1, times: int = 1) -> None:
        """Click where the mouse is."""
        self._connect()
        for _ in range(times):
            for is_down in (1, 0):
                _xtest().XTestFakeButtonEvent(self._display, button, is_down, 0)
            self._sync()
            time.sleep(_LEARN_SECONDS)

    def scroll(self, notches: int) -> None:
        """Turn the mouse wheel over the window in use, down or, with a negative number, up."""
        x, y, width, height = self.focus().box
        before = self.pointer()
        self.move(x + width // 2, y + height // 2)
        for _ in range(abs(notches)):
            for is_down in (1, 0):
                button = _WHEEL_DOWN if notches > 0 else _WHEEL_UP
                _xtest().XTestFakeButtonEvent(self._display, button, is_down, 0)
            self._sync()
            time.sleep(_KEY_SECONDS)
        self.move(*before)

    # --- How it talks to the screen -----------------------------------------------------------

    def _connect(self) -> int:
        if self._display is None:
            if not os.environ.get("DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland":
                raise ActionError(_UNAVAILABLE)
            self._display = _x11().XOpenDisplay(None)
            if not self._display:
                self._display = None
                raise ActionError(_UNAVAILABLE)
            self._root = _x11().XDefaultRootWindow(self._display)
        return self._display

    def _sync(self) -> None:
        _x11().XSync(self._display, 0)

    def _atom(self, name: str) -> int:
        return _x11().XInternAtom(self._connect(), name.encode(), 0)

    def _active(self) -> int:
        self._connect()
        return next(iter(self._numbers(self._root, "_NET_ACTIVE_WINDOW")), 0)

    def _ask(self, what: str, window: int, *values: int) -> None:
        """Ask the window manager for something."""
        event = _Event()
        event.client.type = _CLIENT_MESSAGE
        event.client.window = window
        event.client.message_type = self._atom(what)
        event.client.format = 32
        for place, value in enumerate(values):
            event.client.data[place] = value
        _x11().XSendEvent(self._display, self._root, 0, _TO_THE_ROOT, byref(event))
        self._sync()

    def _describe(self, window: int) -> Window | None:
        """None for panels, the wallpaper, menus and the like."""
        kinds = self._numbers(window, "_NET_WM_WINDOW_TYPE")
        states = set(self._numbers(window, "_NET_WM_STATE"))
        normal = {self._atom(f"_NET_WM_WINDOW_TYPE_{kind}") for kind in ("NORMAL", "DIALOG")}
        if kinds and not normal & set(kinds):
            return None
        name = self._text(window, "_NET_WM_NAME") or self._text(window, "WM_NAME")
        return Window(
            window,
            self._text(window, "WM_CLASS").split("\0")[-1].lower(),
            name,
            next(iter(self._numbers(window, "_NET_WM_PID")), 0),
            next(iter(self._numbers(window, "_NET_WM_DESKTOP")), 0),
            self._atom("_NET_WM_STATE_HIDDEN") in states,
            self._place(window),
        )

    def _place(self, window: int) -> tuple[int, int, int, int]:
        display = self._connect()
        other, x, y = c_ulong(), c_int(), c_int()
        width, height, unused = c_uint(), c_uint(), c_uint()
        _x11().XGetGeometry(
            *(display, window, byref(other), byref(x), byref(y), byref(width), byref(height)),
            *(byref(unused), byref(unused)),
        )
        _x11().XTranslateCoordinates(
            display, window, self._root, 0, 0, byref(x), byref(y), byref(other)
        )
        return x.value, y.value, width.value, height.value

    def _numbers(self, window: int, name: str) -> list[int]:
        data, count, size = self._property(window, name)
        if not data or size != 32:
            return []
        try:
            return list(ctypes.cast(data, POINTER(c_ulong))[:count])
        finally:
            _x11().XFree(data)

    def _text(self, window: int, name: str) -> str:
        data, count, _ = self._property(window, name)
        if not data:
            return ""
        try:
            return ctypes.string_at(data, count).decode(errors="replace").strip("\0")
        finally:
            _x11().XFree(data)

    def _property(self, window: int, name: str) -> tuple[c_void_p, int, int]:
        kind, size, count, rest, data = c_ulong(), c_int(), c_ulong(), c_ulong(), c_void_p()
        _x11().XGetWindowProperty(
            *(self._display, window, self._atom(name), 0, 4096, 0, 0),
            *(byref(kind), byref(size), byref(count), byref(rest), byref(data)),
        )
        return data, count.value, size.value

    # --- What the keys mean on this keyboard ---------------------------------------------------

    def _keyboard(self) -> tuple[int, bool]:
        """The layout that is on now, and whether Caps Lock is on."""
        state = _KeyboardState()
        _x11().XkbGetState(self._connect(), _CORE_KEYBOARD, byref(state))
        return state.group, bool(state.locked_mods & _CAPS_LOCK)

    @contextmanager
    def _no_caps_lock(self) -> Iterator[None]:
        """Otherwise a password would arrive with its letters the wrong way round."""
        was_on = self._keyboard()[1]
        try:
            if was_on:
                _x11().XkbLockModifiers(self._display, _CORE_KEYBOARD, _CAPS_LOCK, 0)
            yield
        finally:
            if was_on:
                self._sync()
                time.sleep(_LEARN_SECONDS)
                _x11().XkbLockModifiers(self._display, _CORE_KEYBOARD, _CAPS_LOCK, _CAPS_LOCK)
                self._sync()

    def _key_codes(self) -> range:
        low, high = c_int(), c_int()
        _x11().XDisplayKeycodes(self._connect(), byref(low), byref(high))
        return range(low.value, high.value + 1)

    def _letters(self) -> dict[int, tuple[int, bool]]:
        """The key for each letter and sign, and whether it needs Shift."""
        layout, _ = self._keyboard()
        found: dict[int, tuple[int, bool]] = {}
        for shift in (False, True):
            for code in self._key_codes():
                symbol = _x11().XkbKeycodeToKeysym(self._display, code, layout, int(shift))
                if symbol:
                    found.setdefault(symbol, (code, shift))
        return found

    def _key(self, name: str) -> tuple[int, bool]:
        symbol = _x11().XStringToKeysym(_KEYS.get(name, name).encode())
        letters = self._letters()
        if symbol not in letters:
            raise ActionError("This keyboard doesn't have that key.")
        return letters[symbol]

    def _press(self, code: int, is_down: bool) -> None:
        _xtest().XTestFakeKeyEvent(self._display, code, int(is_down), 0)

    def _tap(self, code: int, shift: bool = False) -> None:
        shift_code = self._key("shift")[0] if shift else 0
        if shift:
            self._press(shift_code, True)
        self._press(code, True)
        self._press(code, False)
        if shift:
            self._press(shift_code, False)

    def _borrow_a_key(self, symbol: int) -> None:
        """Give an unused key this letter for a moment."""
        used = {code for code, _ in self._letters().values()}
        spare = next((code for code in reversed(self._key_codes()) if code not in used), None)
        if spare is None:
            raise ActionError("I can't type one of these letters on this keyboard.")
        try:
            self._teach(spare, symbol)
            self._tap(spare)
            self._sync()
            time.sleep(_LEARN_SECONDS)
        finally:
            self._teach(spare, 0)

    def _teach(self, code: int, symbol: int) -> None:
        both = (c_ulong * 2)(symbol, symbol)
        _x11().XChangeKeyboardMapping(self._display, code, 2, both, 1)
        self._sync()
        time.sleep(_LEARN_SECONDS)


def _symbol(letter: str) -> int:
    """X11's number for a letter."""
    special = {"\n": 0xFF0D, "\t": 0xFF09}
    code = ord(letter)
    return special.get(letter) or (code if code < 0x100 else 0x01000000 + code)


class _ClientMessage(ctypes.Structure):
    _fields_: Sequence = [
        ("type", c_int),
        ("serial", c_ulong),
        ("send_event", c_int),
        ("display", c_void_p),
        ("window", c_ulong),
        ("message_type", c_ulong),
        ("format", c_int),
        ("data", c_long * 5),
    ]


class _Event(ctypes.Union):
    _fields_: Sequence = [("client", _ClientMessage), ("size", c_long * 24)]


class _KeyboardState(ctypes.Structure):
    _fields_: Sequence = [
        ("group", ctypes.c_ubyte),
        ("locked_group", ctypes.c_ubyte),
        ("base_group", ctypes.c_ushort),
        ("latched_group", ctypes.c_ushort),
        ("mods", ctypes.c_ubyte),
        ("base_mods", ctypes.c_ubyte),
        ("latched_mods", ctypes.c_ubyte),
        ("locked_mods", ctypes.c_ubyte),
        ("others", ctypes.c_ubyte * 8),
    ]


_ErrorHandler = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)


@_ErrorHandler
def _ignore(_display: int, _error: int) -> int:
    """A window may close while it is being looked at. By default that would end this program."""
    return 0


@cache
def _x11() -> SimpleNamespace:
    numbers, number = POINTER(c_ulong), POINTER(c_int)
    sizes = POINTER(c_uint)
    return _library(
        "libX11.so.6",
        XOpenDisplay=(c_void_p, c_char_p),
        XDefaultRootWindow=(c_ulong, c_void_p),
        XSync=(c_int, c_void_p, c_int),
        XFree=(c_int, c_void_p),
        XSetErrorHandler=(c_void_p, _ErrorHandler),
        XInternAtom=(c_ulong, c_void_p, c_char_p, c_int),
        XSendEvent=(c_int, c_void_p, c_ulong, c_int, c_long, c_void_p),
        XIconifyWindow=(c_int, c_void_p, c_ulong, c_int),
        XGetWindowProperty=(
            *(c_int, c_void_p, c_ulong, c_ulong, c_long, c_long, c_int, c_ulong),
            *(numbers, number, numbers, numbers, POINTER(c_void_p)),
        ),
        XGetGeometry=(
            *(c_int, c_void_p, c_ulong, numbers, number, number),
            *(sizes, sizes, sizes, sizes),
        ),
        XTranslateCoordinates=(
            *(c_int, c_void_p, c_ulong, c_ulong, c_int, c_int),
            *(number, number, numbers),
        ),
        XQueryPointer=(
            *(c_int, c_void_p, c_ulong, numbers, numbers),
            *(number, number, number, number, sizes),
        ),
        XGetSelectionOwner=(c_ulong, c_void_p, c_ulong),
        XStringToKeysym=(c_ulong, c_char_p),
        XDisplayKeycodes=(c_int, c_void_p, number, number),
        XkbKeycodeToKeysym=(c_ulong, c_void_p, c_uint, c_int, c_int),
        XkbGetState=(c_int, c_void_p, c_uint, c_void_p),
        XkbLockModifiers=(c_int, c_void_p, c_uint, c_uint, c_uint),
        XChangeKeyboardMapping=(c_int, c_void_p, c_int, c_int, numbers, c_int),
    )


@cache
def _xtest() -> SimpleNamespace:
    return _library(
        "libXtst.so.6",
        XTestFakeKeyEvent=(c_int, c_void_p, c_uint, c_int, c_ulong),
        XTestFakeButtonEvent=(c_int, c_void_p, c_uint, c_int, c_ulong),
        XTestFakeMotionEvent=(c_int, c_void_p, c_int, c_int, c_int, c_ulong),
    )


def _library(name: str, **functions: tuple) -> SimpleNamespace:
    """These functions, told what they take and give. Otherwise numbers would lose their half."""
    try:
        library = ctypes.CDLL(name)
    except OSError:
        raise ActionError(_UNAVAILABLE) from None
    for function, (result, *arguments) in functions.items():
        getattr(library, function).restype = result
        getattr(library, function).argtypes = arguments
    if "XSetErrorHandler" in functions:
        library.XSetErrorHandler(_ignore)
    return SimpleNamespace(**{function: getattr(library, function) for function in functions})
