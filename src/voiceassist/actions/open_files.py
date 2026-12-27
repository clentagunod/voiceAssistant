"""What can be done with a file while it is open: closing it, bringing it to the front and so on.

LibreOffice knows which file is in which window. Other programs show its name in the title of their
window, or were started with it. Nothing here says that name: a file is called by its number.
"""

import re
from pathlib import Path
from typing import Protocol

from voiceassist.actions.apps import installed_apps
from voiceassist.actions.desktop import Desktop, Window
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.files import FOLDER, WEB_PAGE, WEBSITE, Files, NumberedFile
from voiceassist.actions.web import Web
from voiceassist.actions.windows import FILE_MANAGERS, Windows, app_of
from voiceassist.system import is_started_with

_START_CENTER = "startcenter"  # LibreOffice's window without a file
_CHANGED = r"[*●•]?\s*"  # how editors mark a file with changes that are not saved
_BETWEEN = r"\s[-—–]\s"  # the parts of a title: "main.py - my course - Visual Studio Code"
_SAVE = "ctrl+s"


class Office(Protocol):
    def titles(self, path: Path | None, end_show: bool) -> list[str]: ...
    def save(self, path: Path) -> None: ...


class OpenFiles:
    def __init__(
        self, files: Files, desktop: Desktop, windows: Windows, web: Web, office: Office
    ) -> None:
        self._files = files
        self._desktop = desktop
        self._windows = windows
        self._web = web
        self._office = office

    def do(self, what: str, number: int | None) -> str:
        """ "close", "front", "minimize", "maximize" or "save". Without a number, "close" is about
        the file in front."""
        if number is None:
            return self._close_this()
        return self.change(what, self._files.get(number), f"file {number}")

    def change(self, what: str, file: NumberedFile, called: str) -> str:
        """`called` is how it is called in replies."""
        if self._is_in_a_browser(file):
            return self._change_page(what, called)
        found, is_office = self._find(file, end_show=what == "close")
        # A folder in an editor is a whole project, and not one of its tabs.
        is_project = file.kind == FOLDER and bool(file.opens)
        if not found:
            raise ActionError(self._not_there(called, may_be_a_tab=not is_project))
        if what == "save":
            return self._save(file, found, is_office, called)
        reply = self._windows.change(what, found, called, only_the_tab=not is_project)
        if what == "close" and is_office:
            self._close_empty_office()
        return reply

    def _close_this(self) -> str:
        window = self._desktop.current()
        windows = [window]
        if window.is_office and (titles := self._office.titles(None, True)):
            windows = [w for w in self._desktop.windows() if w.title in titles] or windows
        self._windows.change("close", windows, "the file", only_the_tab=True)
        if window.is_office:
            self._close_empty_office()
        return "Closing the file."

    # --- Which window it is ---------------------------------------------------------------------

    def _find(self, file: NumberedFile, end_show: bool) -> tuple[list[Window], bool]:
        """The windows that show it, and whether they are LibreOffice's."""
        windows = self._desktop.windows()
        uses_office = any(window.is_office for window in windows)
        if uses_office and (titles := self._office.titles(file.path, end_show)):
            now = [w for w in self._desktop.windows() if w.is_office]
            named = [w for w in now if w.title in titles]
            return [w for w in now if _presents(w, file.path)] + named, True
        others = [window for window in windows if not window.is_office]
        found = [window for window in others if self._shows(window, file)]
        # A page can have the same name as a file.
        found = [w for w in found if not self._windows.is_browser(w)] or found
        if len(found) > 1:
            if certain := [w for w in found if _is_started_with(w, file.path, others)]:
                return certain, False
            raise ActionError(
                "I see more than one window like that. Click the right one, and then say, for "
                "example, “close this window”."
            )
        if not found:  # Some players show the title of a song instead of the name of its file.
            single = (w for w in others if not self._windows.has_tabs(w))
            found = [w for w in single if _is_started_with(w, file.path, others)]
        return found, False

    def _shows(self, window: Window, file: NumberedFile) -> bool:
        name = re.escape(file.path.name)
        if file.kind != FOLDER:
            return re.match(rf"{_CHANGED}{name}(?!\S)", window.title) is not None
        if file.opens:
            app = installed_apps().get(file.opens)
            is_right = app is None or app_of(window, {app.id: app}) is not None
        else:
            is_right = window.kind.rpartition(".")[2] in FILE_MANAGERS
        part = rf"(?:^{_CHANGED}|{_BETWEEN}){name}(?=$|{_BETWEEN}|\s\()"
        return is_right and re.search(part, window.title) is not None

    def _not_there(self, called: str, may_be_a_tab: bool) -> str:
        if may_be_a_tab and any(map(self._windows.has_tabs, self._desktop.windows())):
            return f"I don't see {called}. If it is behind another tab, go to that tab first."
        return f"{called[0].upper()}{called[1:]} isn't open."

    # --- What happens to it ---------------------------------------------------------------------

    def _save(self, file: NumberedFile, found: list[Window], is_office: bool, called: str) -> str:
        if is_office:
            self._office.save(file.path)
        else:
            self._desktop.focus(found[0])
            self._desktop.press(_SAVE)
        return f"Saving {called}."

    def _close_empty_office(self) -> None:
        """Without a file, LibreOffice would stay on the screen with its start window."""
        left = [window for window in self._desktop.windows() if window.is_office]
        if all(window.kind.endswith(_START_CENTER) for window in left):
            for window in left:
                self._desktop.close(window)

    def _is_in_a_browser(self, file: NumberedFile) -> bool:
        if file.kind not in (WEBSITE, WEB_PAGE):
            return False
        app = installed_apps().get(file.opens)
        return app is None or app.is_browser

    def _change_page(self, what: str, called: str) -> str:
        """No browser tells which address is in which tab."""
        window = self._web.window()
        if what == "close":
            question = f"I can't tell which tab is {called}. Should I close the one in front?"
            raise NeedsYes(question, lambda: self._close_tab(window))
        if what == "save":
            raise ActionError(f"I can't save {called}, because it is a page in the browser.")
        return self._windows.change(what, [window], called)

    def _close_tab(self, window: Window) -> str:
        self._windows.change("close", [window], "the tab", only_the_tab=True)
        return "Closing the tab."


def _presents(window: Window, path: Path) -> bool:
    """Whether this is LibreOffice's slideshow of that file: "Presenting: water"."""
    return window.title.endswith(f": {path.stem}")


def _is_started_with(window: Window, path: Path, windows: list[Window]) -> bool:
    """Only for a program with a single window. Otherwise it could be any of them."""
    is_only_one = [w.process for w in windows].count(window.process) == 1
    return is_only_one and is_started_with(window.process, path)
