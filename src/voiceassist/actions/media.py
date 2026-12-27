"""Music and videos, in whatever program plays them. Browsers and players all offer the same
remote control on the desktop's message bus (MPRIS)."""

import json
from typing import Any

from voiceassist.actions.errors import ActionError
from voiceassist.system import run_tool

_PREFIX = "org.mpris.MediaPlayer2."
_PLACE = ("/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player")
_MOST_LIKELY = ("Playing", "Paused")
_SKIP_SECONDS = 10


def media(what: str, seconds: int | None = None) -> str:
    """Play, Pause, Next, Previous, "about", or "forward" and "back" by some seconds."""
    player = _player()
    if what == "about":
        return _what_is_playing(player)
    if what in ("forward", "back"):
        step = (seconds or _SKIP_SECONDS) * (1 if what == "forward" else -1)
        done = _bus("call", "--", player, *_PLACE, "Seek", "x", str(step * 1_000_000))
    else:
        done = _bus("call", player, *_PLACE, what)
    if done is None:
        raise ActionError("That player didn't do it.")
    return ""


def _player() -> str:
    """The program that plays something, or that played last."""
    lines = (_bus("list", "--no-legend") or "").splitlines()
    names = [line.split()[0] for line in lines if line.startswith(_PREFIX)]
    states = {name: _read(name, "PlaybackStatus") for name in names}
    for state in _MOST_LIKELY:
        if name := next((name for name in names if states[name] == state), None):
            return name
    raise ActionError("Nothing is playing.")


def _what_is_playing(player: str) -> str:
    about = _read(player, "Metadata") or {}
    title = about.get("xesam:title", {}).get("data", "")
    artists = about.get("xesam:artist", {}).get("data") or []
    if not title:
        return "I can't tell what is playing."
    return f"This is {title}{f' by {artists[0]}' if artists and artists[0] else ''}."


def _read(player: str, name: str) -> Any:
    answer = _bus("--json=short", "get-property", player, *_PLACE, name)
    try:
        return json.loads(answer or "{}").get("data")
    except json.JSONDecodeError:
        return None


def _bus(*command: str) -> str | None:
    return run_tool("busctl", "--user", *command)
