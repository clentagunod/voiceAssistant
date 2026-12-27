"""User names and passwords that it types for you.

The passwords are only in the desktop's keyring. The database has the names, and never a password.
Before it types one, it looks whether the cursor really is in a password field.
"""

from dataclasses import dataclass
from pathlib import Path

from voiceassist.actions.desktop import Desktop
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.screen import Screen
from voiceassist.core.text import by_name, words
from voiceassist.storage.shelf import Shelf
from voiceassist.system import SYSTEM_PYTHON, run_tool

LOGINS = "login"  # the shelf in the database
_KEYRING = Path(__file__).parents[1] / "helpers" / "keyring.py"
_KEYRING_SECONDS = 30  # The desktop may ask for the keyring's own password first.
_KEYRING_PROBLEM = "I couldn't use the keyring of this desktop."


@dataclass(frozen=True)
class Login:
    name: str  # what to say, such as "Gmail"
    user: str
    key: str  # what its password is called in the keyring
    title: str = ""  # words in the title of its window, if its name is not in there


class Logins:
    def __init__(self, shelf: Shelf[Login], desktop: Desktop, screen: Screen) -> None:
        self._shelf = shelf
        self._desktop = desktop
        self._screen = screen

    def fill_in(self, what: str, said: str | None) -> str:
        """`what` is user, password or both. Without a name, the window tells which login fits."""
        login, is_sure = self._find(said)
        if what == "user":
            self._desktop.write(login.user)
            return ""
        fits = "password" if what == "password" else "field"
        if is_sure and self._screen.focused() == fits:
            return self._type(login, what)
        doubt = "I can't see whether the cursor is in the right field." if is_sure else ""
        question = f"{doubt} Should I type your password for {login.name}?".strip()
        raise NeedsYes(question, lambda: self._type(login, what))

    def _type(self, login: Login, what: str) -> str:
        password = read_password(login.key)
        if what == "both":
            self._desktop.write(login.user)
            self._desktop.press("tab")
        self._desktop.write(password)
        return ""

    def _find(self, said: str | None) -> tuple[Login, bool]:
        """The login, and whether it is certain that this one was meant."""
        saved = [entry.value for entry in self._shelf.all()]
        if not saved:
            raise ActionError("There are no logins yet. Add them on the Organizer page.")
        if said:
            if found := by_name(said, saved, lambda login: login.name):
                return found, True
            raise ActionError(f"There is no login called “{said}”.")
        title = set(words(self._desktop.current().title))
        fits = [login for login in saved if set(words(login.title or login.name)) <= title]
        if len(fits) == 1:
            return fits[0], True
        if len(saved) == 1:
            return saved[0], False
        raise ActionError("For which login? Say “fill in my password for” and its name.")


def save_password(key: str, password: str) -> None:
    if _keyring("save", key, password) is None:
        raise ActionError(_KEYRING_PROBLEM)


def read_password(key: str) -> str:
    password = _keyring("read", key)
    if not password:
        raise ActionError("I can't find that password in the keyring. Enter it again.")
    return password


def forget_password(key: str) -> None:
    _keyring("forget", key)


def _keyring(what: str, key: str, password: str | None = None) -> str | None:
    command = SYSTEM_PYTHON, "-I", str(_KEYRING), what, key
    return run_tool(*command, seconds=_KEYRING_SECONDS, send=password)
