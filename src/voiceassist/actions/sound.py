"""The volume of this computer's speakers, changed with the sound system's own tool."""

import re

from voiceassist.actions.errors import ActionError
from voiceassist.system import run_tool

_SPEAKERS = "@DEFAULT_SINK@"


def change_volume(by: int) -> int:
    """Louder or, with a negative number, softer. Returns the new volume in percent."""
    levels = re.findall(r"(\d+)%", _pactl("get-sink-volume"))
    if not levels:
        raise ActionError("I couldn't read the volume.")
    return set_volume(int(levels[0]) + by)


def set_volume(percent: int) -> int:
    percent = min(100, max(0, percent))  # Above 100 the sound gets distorted.
    _pactl("set-sink-volume", f"{percent}%")
    return percent


def mute(is_muted: bool) -> None:
    _pactl("set-sink-mute", "1" if is_muted else "0")


def _pactl(command: str, *values: str) -> str:
    result = run_tool("pactl", command, _SPEAKERS, *values)
    if result is None:
        raise ActionError("I couldn't reach the sound system.")
    return result
