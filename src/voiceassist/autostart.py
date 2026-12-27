"""Starts the assistant when the user logs in, with the desktop's own list of such programs."""

import os
import re
import sys
from pathlib import Path

from voiceassist.paths import PROJECT_ROOT

_SPECIAL = re.compile(r'(["`$\\])')


def _entry() -> Path:
    folder = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(folder) / "autostart" / "voiceassist.desktop"


def is_on() -> bool:
    """The desktop's own settings can switch it off too, which leaves the file but hides it."""
    try:
        lines = _entry().read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return "Hidden=true" not in lines


def switch(on: bool) -> None:
    if on == is_on():
        return
    path = _entry()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Voice Assistant\n"
        "Comment=Waits next to the clock until its name is called\n"
        f"Exec={_quoted(sys.executable)} -m voiceassist gui --background\n"
        f"Path={PROJECT_ROOT}\n"
        "Terminal=false\n",
        encoding="utf-8",
    )


def _quoted(path: str) -> str:
    """As the rules for these files want it. A percent sign would start a placeholder."""
    return '"' + _SPECIAL.sub(r"\\\1", path).replace("\\", "\\\\").replace("%", "%%") + '"'
