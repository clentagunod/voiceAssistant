"""Switches the accessibility service of the desktop, which tells programs what is on the screen."""

from voiceassist.storage.database import Database
from voiceassist.system import run_tool

_STATUS = "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Status", "IsEnabled"


def apply(database: Database) -> None:
    """Turn it on for clicking by voice. It is only turned off again if this turned it on,
    because other people cannot use a computer without it."""
    if database.get("clicking.enabled"):
        if not _is_on() and _switch(True):
            database.set("clicking.turned_on", True)
    elif database.get("clicking.turned_on"):
        _switch(False)
        database.set("clicking.turned_on", False)


def _is_on() -> bool:
    return (run_tool("busctl", "--user", "get-property", *_STATUS) or "").strip() == "b true"


def _switch(on: bool) -> bool:
    value = "true" if on else "false"
    return run_tool("busctl", "--user", "set-property", *_STATUS, "b", value) is not None
