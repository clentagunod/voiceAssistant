"""The apps in this computer's menu, those that the user added, and how to start them.

Each one in the menu is described by a small .desktop file. Only the person using this computer
decides which of them the assistant may open; see library.py.
"""

import os
import re
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path

from voiceassist.system import start_program

OWN_APPS = "app"  # the shelf in the database
_OWN_ID = "own-"
# Places in a command where the desktop would put files to open. There are none here.
_FIELD_CODE = re.compile(r"%[fFuUdDnNickvm]")
_MAKERS = re.compile(r"^(?:google|mozilla|microsoft|gnome|xfce|libreoffice) (?=\w)", re.IGNORECASE)
_HEADER = re.compile(r"\[(?:Desktop Entry|Desktop Action (?P<shortcut>[\w-]+))\]")


@dataclass(frozen=True)
class App:
    id: str  # "firefox", or "firefox:new-window" for one of the shortcuts in its menu
    name: str
    command: tuple[str, ...]
    kind: str = ""  # what it is, such as "Web Browser"
    is_settings: bool = False
    is_browser: bool = False
    about: str = ""  # such as "Browse the World Wide Web"
    shortcut: str = ""  # such as "New Window"
    window: str = ""  # what its windows call themselves, if that is something else

    @property
    def title(self) -> str:
        return f"{self.name}: {self.shortcut}" if self.shortcut else f"Open {self.name}"

    @property
    def works(self) -> bool:
        """Whether its program is really on this computer."""
        return shutil.which(self.command[0]) is not None


@dataclass(frozen=True)
class OwnApp:
    """A program that is not in the menu, or an app together with something to open."""

    name: str  # what to say after "open"
    program: str  # the id of an app in the menu, or the path of a program
    opens: str = ""  # a file or folder


def as_app(number: int, own: OwnApp, installed: dict[str, App]) -> App:
    """What the user added, as an app like all the others."""
    base = installed.get(own.program)
    command = base.command if base else (own.program,)
    about = f"{base.name} with a file or folder" if base and own.opens else ""
    return App(f"{_OWN_ID}{number}", own.name, (*command, *filter(None, [own.opens])), about=about)


def own_number(app: str) -> int | None:
    """The number of an app that the user added, or None if this is one from the menu."""
    number = app.removeprefix(_OWN_ID)
    return int(number) if number != app and number.isdecimal() else None


def installed_apps() -> dict[str, App]:
    """Everything the desktop's own menu would show."""
    apps: dict[str, App] = {}
    seen = set()
    for folder in _menu_folders():
        for path in sorted(folder.rglob("*.desktop")):
            name = "-".join(path.relative_to(folder).with_suffix("").parts)
            if name in seen:
                continue  # The user's own version of an app hides the system's.
            seen.add(name)
            for app in _read(name, path):
                apps[app.id] = app
    # Many shortcuts, such as "new window", only do what the app itself does.
    main = {app.command for app in apps.values() if not app.shortcut}
    return {id: app for id, app in apps.items() if not app.shortcut or app.command not in main}


def names_of(app: App) -> list[str]:
    """ "Firefox Web Browser" -> firefox web browser, firefox."""
    name = app.name.lower()
    names = [name, _MAKERS.sub("", name), name.removesuffix(app.kind.lower()).strip()]
    return list(dict.fromkeys(filter(None, names)))


def open_app(app: App, *files: str) -> None:
    start_program(*app.command, *files)


def _menu_folders() -> list[Path]:
    own = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    shared = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [Path(folder) / "applications" for folder in [own, *shared.split(":")] if folder]


def _read(name: str, path: Path) -> list[App]:
    """The app in this file and its shortcuts. Empty if the menu would not show it."""
    try:
        sections = _sections(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return []
    entry = sections.get("", {})
    if entry.get("Type") != "Application" or not _is_shown(entry):
        return []
    name_shown, kind = entry.get("Name", ""), entry.get("GenericName", "")
    categories = entry.get("Categories", "").split(";")
    app = App(
        name,
        name_shown,
        _command(entry.get("Exec", "")),
        kind,
        is_settings="Settings" in categories,
        is_browser="WebBrowser" in categories,
        about=entry.get("Comment", "") or kind,
        window=entry.get("StartupWMClass", "").lower(),
    )
    apps = [app]
    for shortcut in filter(None, entry.get("Actions", "").split(";")):
        part = sections.get(shortcut, {})
        command = _command(part.get("Exec", ""))
        if part.get("Name"):
            apps.append(App(f"{name}:{shortcut}", name_shown, command, kind, shortcut=part["Name"]))
    return [app for app in apps if app.name and app.command]


def _sections(text: str) -> dict[str, dict[str, str]]:
    """The settings under "Desktop Entry" (as "") and under each shortcut, without translations."""
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for line in text.splitlines():
        if line.startswith("["):
            header = _HEADER.fullmatch(line.strip())
            current = sections.setdefault(header["shortcut"] or "", {}) if header else None
        elif current is not None and "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            current.setdefault(key.strip(), value.strip())
    return sections


def _is_shown(entry: dict[str, str]) -> bool:
    if "true" in (entry.get("NoDisplay"), entry.get("Hidden"), entry.get("Terminal")):
        return False
    desktops = set(os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")) - {""}
    only, never = (set(entry.get(k, "").split(";")) - {""} for k in ("OnlyShowIn", "NotShowIn"))
    if (only and not only & desktops) or never & desktops:
        return False
    return not entry.get("TryExec") or shutil.which(entry["TryExec"]) is not None


def _command(line: str) -> tuple[str, ...]:
    try:
        parts = shlex.split(line)
    except ValueError:
        return ()
    parts = [_FIELD_CODE.sub("", part).replace("%%", "%") for part in parts]
    return tuple(part for part in parts if part)
