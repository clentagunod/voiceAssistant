"""Searches, websites and the browser. It opens what the desktop calls the default browser."""

import re
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

from voiceassist.actions.apps import App, installed_apps, open_app
from voiceassist.actions.desktop import Desktop, Window
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import desktop_open
from voiceassist.actions.windows import Windows, app_of
from voiceassist.system import run_tool, wait_for

_GOOGLE = "https://www.google.com/search?q="
_YOUTUBE = "https://www.youtube.com/"
_LOOKUP_SECONDS = 8
_ON_YOUTUBE = re.compile(r"\s+on you ?tube(?: music)?$", re.IGNORECASE)
_ARTISTS_ALBUM = re.compile(r"(.+)['’]s album (.+)", re.IGNORECASE)
_ALBUM_BY = re.compile(r"(.+) album by (.+)", re.IGNORECASE)
_ADDRESS = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[\w.~/-]*)?")
_SPOKEN_SIGNS = (
    (re.compile(r"\s*\b(?:dot|point)\b\s*"), "."),
    (re.compile(r"\s*\bslash\b\s*"), "/"),
    (re.compile(r"\s*\b(?:dash|hyphen)\b\s*"), "-"),
    (re.compile(r"^\s*(?:https?://)?(?:www\.)?"), ""),
)
_LAST_TAB = 9  # to browsers, 9 is always the last one
_CHROMIUM = ("chrom", "brave", "edge", "vivaldi", "opera")  # what the programs are called
# Only with this, these browsers tell the accessibility service what is on a page.
_READABLE = "--force-renderer-accessibility"
_SAME_TABS = "--restore-last-session"
_CLOSING_SECONDS = 8
# The second one helps if the desktop has a name of its own for the browser.
_WHICH_BROWSER = (
    ("xdg-settings", "get", "default-web-browser"),
    ("xdg-mime", "query", "default", "x-scheme-handler/https"),
)


class Web:
    def __init__(
        self, desktop: Desktop, windows: Windows, is_readable: Callable[[], bool] = lambda: False
    ) -> None:
        """`is_readable` tells whether the browser should show others what is on its pages."""
        self._desktop = desktop
        self._windows = windows
        self._is_readable = is_readable

    def open(self, address: str = "") -> None:
        """Open the browser, or this address in it."""
        browser = _default_browser()
        if browser is None:
            if not address:
                raise ActionError("I couldn't find a browser on this computer.")
            desktop_open(address)
            return
        self._start(browser, *filter(None, [address]))

    def restart(self) -> str:
        """Close it and open it again with the same tabs, so that its pages can be read."""
        window = self.window()
        browser = app_of(window, installed_apps())
        if browser is None or not _is_chromium(browser):
            raise ActionError("Close this browser and open it again. Then I can read its pages.")

        def is_closed() -> bool:
            return all(other.kind != window.kind for other in self._desktop.windows())

        for other in self._desktop.windows():
            if other.kind == window.kind:
                self._desktop.close(other)
        if not wait_for(is_closed, _CLOSING_SECONDS):
            raise ActionError("The browser is still open. It may be waiting for an answer.")
        self._start(browser, _SAME_TABS)
        return ""

    def search(self, address: str, text: str) -> str:
        """`address` is from the list and ends where the text belongs."""
        self.open(address + quote(text, safe=""))
        return f"Searching for {text}."

    def play(self, kind: str, text: str) -> str:
        """Open a song or start an album at its first available track."""
        query = _ON_YOUTUBE.sub("", text.strip(" \t\n,.!?"))
        if not query:
            raise ActionError("Which song, artist or album should I play?")
        # These fit “play …” because the word “album” is in the middle of the request.
        if kind == "song":
            if owned := _ARTISTS_ALBUM.fullmatch(query):
                kind, query = "album", f"{owned[2]} by {owned[1]}"
            elif named := _ALBUM_BY.fullmatch(query):
                kind, query = "album", f"{named[1]} by {named[2]}"
        script = str(Path(__file__).with_name("youtube.py"))
        found = run_tool(sys.executable, "-I", script, kind, send=query, seconds=_LOOKUP_SECONDS)
        if not found:
            wanted = "album" if kind == "album" else "song"
            self.search(_YOUTUBE + "results?search_query=", f"{query} {wanted}")
            return "I couldn't start playback. I opened the YouTube search results."
        self.open(f"{_YOUTUBE}watch?v={found}&autoplay=1")
        return "Opening YouTube."

    def visit(self, address: str, said: str | None = None) -> str:
        """A website from the list, or one that was said: "example dot com"."""
        if said is None:
            self.open(address)
            return ""
        spoken = said.lower()
        for sign, written in _SPOKEN_SIGNS:
            spoken = sign.sub(written, spoken)
        spoken = spoken.replace(" ", "")
        if not _ADDRESS.fullmatch(spoken):
            return self.search(_GOOGLE, said)
        self.open(f"https://{spoken}")
        return f"Opening {spoken}."

    def press(self, keys: str) -> str:
        """Keys for the browser. What Firefox does differently comes after a "|"."""
        window = self._focus()
        others, _, firefox = keys.partition("|")
        self._desktop.press(firefox if firefox and _is_firefox(window) else others)
        return ""

    def go_to_tab(self, number: int) -> str:
        if not 1 <= number < _LAST_TAB:
            raise ActionError("I can only go to the first 8 tabs, or to the last one.")
        return self.press(f"ctrl+{number}|alt+{number}")

    def find(self, text: str) -> str:
        self.press("ctrl+f")
        self._desktop.write(text)
        self._desktop.press("enter")
        return ""

    def _focus(self) -> Window:
        """Bring the browser that was used last to the front."""
        return self._desktop.focus(self.window())

    def window(self) -> Window:
        """The one that was used last."""
        window = next(filter(self._windows.is_browser, self._desktop.windows()), None)
        if window is None:
            raise ActionError("No browser is open.")
        return window

    def _start(self, browser: App, *arguments: str) -> None:
        flags = [_READABLE] if self._is_readable() and _is_chromium(browser) else []
        try:
            open_app(browser, *flags, *arguments)
        except OSError:
            raise ActionError("I couldn't open the browser.") from None


def _default_browser() -> App | None:
    apps = installed_apps()
    names = (run_tool(*question) or "" for question in _WHICH_BROWSER)
    found = (apps.get(name.strip().removesuffix(".desktop")) for name in names)
    return next(filter(None, found), None)


def _is_chromium(browser: App) -> bool:
    return any(name in Path(browser.command[0]).name for name in _CHROMIUM)


def _is_firefox(window: Window) -> bool:
    return any(name in window.kind for name in ("firefox", "librewolf", "navigator"))
