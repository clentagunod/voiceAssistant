"""Commands about windows: closing and arranging them, and switching between them."""

from collections.abc import Callable, Sequence
from pathlib import Path

from rapidfuzz.fuzz import ratio

from voiceassist.actions.apps import App, OwnApp, installed_apps, names_of, own_number
from voiceassist.actions.desktop import Desktop, Window
from voiceassist.actions.errors import ActionError
from voiceassist.core.text import by_name, sound_key, words
from voiceassist.storage.shelf import Shelf
from voiceassist.system import wait_for

_GOOD_ENOUGH = 0.75
_CLOSING_SECONDS = 3  # After that, a window that is still there is asking something.
_CLOSE_TAB = "ctrl+w"
FILE_MANAGERS = {"nemo", "thunar", "nautilus", "caja", "dolphin", "pcmanfm"}
# What opens several things in one window, besides browsers.
_WITH_TABS = (
    FILE_MANAGERS
    | {"xed", "gedit", "pluma", "mousepad", "texteditor", "gnome-text-editor", "kate", "geany"}
    | {"code", "vscode", "codium", "vscodium", "sublime_text"}
)
# What people add to a name: "the calculator window".
_AROUND_A_NAME = {
    "the",
    "my",
    "app",
    "application",
    "program",
    "window",
    "website",
    "page",
    "again",
    "please",
}


class Windows:
    def __init__(self, desktop: Desktop) -> None:
        self._desktop = desktop
        self._changes: dict[str, Callable[[Window], None]] = {
            "minimize": desktop.minimize,
            "maximize": desktop.maximize,
            "restore": desktop.restore,
            "left": lambda window: desktop.tile(window, "left"),
            "right": lambda window: desktop.tile(window, "right"),
            "center": lambda window: desktop.tile(window, "center"),
            "on-top": lambda window: desktop.keep_on_top(window, True),
            "not-on-top": lambda window: desktop.keep_on_top(window, False),
        }

    def do(self, what: str) -> str:
        """One of the changes above, or something about all windows."""
        if what == "current":
            return f"The active app is {self._name(self._desktop.current())}."
        if what == "close":
            window = self._desktop.current()
            return self.change("close", [window], self._name(window))
        if what in self._changes:
            self._changes[what](self._desktop.current())
        elif what == "next":
            self._desktop.focus(self._the_one_before())
        elif what in ("close-all", "close-others"):
            keep = self._desktop.current().id if what == "close-others" else None
            windows = [w for w in self._desktop.windows() if w.id != keep]
            if not windows:
                return "No other window is open." if keep else "No window is open."
            return self.change("close", windows, "the other windows" if keep else "all windows")
        elif what in ("hide-all", "show-all"):
            self._desktop.show_desktop(what == "hide-all")
        elif what == "list":
            return self._list()
        return ""

    def with_app(self, what: str, app: App) -> str:
        """ "close", "front", or one of the changes above, for every window of an app."""
        found = [w for w in self._desktop.windows() if app_of(w, {app.id: app})]
        if not found:
            raise ActionError(f"{app.name} isn't open.")
        return self.change(what, found, app.name)

    def with_named(self, what: str, said: str) -> str:
        """The same for whatever somebody called it. That may also be a word in a title."""
        found, is_app = self._find(said, closing=what == "close")
        windows = [found]
        if what == "close" and is_app and found.kind:
            windows = [w for w in self._desktop.windows() if w.kind == found.kind]
        return self.change(what, windows, self._name(found), only_the_tab=not is_app)

    def status(self, said: str) -> str:
        """Report open windows, including minimized ones, without looking at their titles."""
        wanted, apps = the_name_in(said), installed_apps()
        windows = [
            w
            for w in self._desktop.windows()
            if _likeness(wanted, w, app_of(w, apps)) >= _GOOD_ENOUGH
        ]
        if not windows:
            return "I don't see any open windows for that app."
        names = list(dict.fromkeys(self._name(w) for w in windows))
        if len(names) > 1:
            return f"More than one app matches: {', '.join(names)}."
        if len(windows) == 1:
            return f"{names[0]} is open" + (" and minimized." if windows[0].is_minimized else ".")
        return f"{names[0]} has {len(windows)} windows open."

    def change(
        self, what: str, windows: Sequence[Window], called: str, only_the_tab: bool = False
    ) -> str:
        if what == "close":
            self._close(windows, called, only_the_tab)
            return f"Closing {called}."
        if what == "front":
            self._desktop.focus(windows[0])
        else:
            for window in windows:
                self._changes[what](window)
            if what == "maximize" or (
                what in ("restore", "left", "right") and windows[0].is_minimized
            ):
                self._desktop.focus(windows[0])  # It may have been hidden.
        return ""

    def has_tabs(self, window: Window) -> bool:
        return window.kind.rpartition(".")[2] in _WITH_TABS or self.is_browser(window)

    def _close(self, windows: Sequence[Window], called: str, only_the_tab: bool) -> None:
        """Close them, and see whether that worked. In a program with tabs, others may be open."""
        tabs = {w.id: w.title for w in windows if only_the_tab and self.has_tabs(w)}
        whole = {w.id for w in windows} - set(tabs)
        for window in windows:
            if window.id in tabs:
                self._desktop.focus(window)
                self._desktop.press(_CLOSE_TAB)
            else:
                self._desktop.close(window)

        def are_closed() -> bool:
            here = self._desktop.windows()
            return not any(w.id in whole or tabs.get(w.id) == w.title for w in here)

        if not wait_for(are_closed, _CLOSING_SECONDS):
            if len(windows) > 1:
                raise ActionError("Some windows are still open. Check for unsaved changes.")
            called = called[0].upper() + called[1:]
            raise ActionError(f"{called} is still open. It may be asking about your changes.")
        for window in self._desktop.windows():
            if window.id in tabs and window.title.lower() == window.kind:
                self._desktop.close(window)  # Without any tab, some editors stay open.

    def go_to_workspace(self, number: int, take_window: bool = False) -> str:
        """Counted from 1, as people do."""
        count = self._desktop.workspaces()
        if not 1 <= number <= count:
            raise ActionError(f"There is no workspace {number}. The last one is {count}.")
        window = self._desktop.current() if take_window else None
        self._desktop.go_to_workspace(number - 1, window)
        return f"Workspace {number}."

    def turn_workspace(self, step: int) -> str:
        number = (self._desktop.workspace() + step) % self._desktop.workspaces() + 1
        return self.go_to_workspace(number)

    def is_browser(self, window: Window) -> bool:
        app = app_of(window, installed_apps())
        return app is not None and app.is_browser

    def _the_one_before(self) -> Window:
        current = self._desktop.current()
        other = next((w for w in self._desktop.windows() if w.id != current.id), None)
        if other is None:
            raise ActionError("There is no other window.")
        return other

    def _list(self) -> str:
        names = list(dict.fromkeys(map(self._name, self._desktop.windows())))
        if not names:
            return "No window is open."
        *others, last = names
        return f"Open are {', '.join(others)} and {last}." if others else f"Only {last} is open."

    def _find(self, said: str, closing: bool = False) -> tuple[Window, bool]:
        """The window, and whether its app is called like that and not only something in it."""
        wanted = the_name_in(said)
        apps = installed_apps()
        windows = self._desktop.windows()
        for is_app, likeness in (
            (True, lambda w: _likeness(wanted, w, app_of(w, apps))),
            (False, lambda w: _in_the_title(wanted, w)),
        ):
            scores = [(likeness(window), window) for window in windows]
            if not scores:
                break
            score, best = max(scores, key=lambda pair: pair[0])
            if score < _GOOD_ENOUGH:
                continue
            if closing and any(
                other.id != best.id
                and (not is_app or other.kind != best.kind)
                and other_score >= score - 0.05
                for other_score, other in scores
            ):
                raise ActionError(
                    "More than one window matches. Say the app name or close this window."
                )
            return best, is_app
        raise ActionError(f"I don't see a window called {said}.")

    @staticmethod
    def _name(window: Window) -> str:
        """What it is, without its title, which may be private."""
        app = app_of(window, installed_apps())
        return app.name if app else window.kind.replace("-", " ").title() or "a window"


def the_name_in(said: str) -> str:
    """ "My calculator window" -> calculator."""
    return " ".join(word for word in words(said) if word not in _AROUND_A_NAME)


def own_app(app: str, shelf: Shelf[OwnApp]) -> OwnApp | None:
    """What the user added, by its id or by what somebody called it."""
    if (number := own_number(app)) is not None:
        return shelf.get(number)
    own, wanted = [entry.value for entry in shelf.all()], the_name_in(app)
    same = (one for one in own if the_name_in(one.name) == wanted != "")
    return next(same, None) or by_name(app, own, lambda one: one.name)


def app_of(window: Window, apps: dict[str, App]) -> App | None:
    """The app in the menu that a window belongs to."""
    for app in apps.values():
        names = (app.id.lower(), Path(app.command[0]).name.lower(), app.window)
        if not app.shortcut and window.kind in names:
            return app
    return None


def _in_the_title(wanted: str, window: Window) -> float:
    return float(bool(wanted) and set(wanted.split()) <= set(words(window.title)))


def _likeness(wanted: str, window: Window, app: App | None) -> float:
    names = [window.kind.replace("-", " ")]
    if app:
        names += [*names_of(app), app.kind.lower(), *(["browser"] if app.is_browser else [])]
    return max(
        (
            max(ratio(wanted, name), ratio(sound_key(wanted), sound_key(name)) * 0.95) / 100
            for name in filter(None, names)
        ),
        default=0.0,
    )
