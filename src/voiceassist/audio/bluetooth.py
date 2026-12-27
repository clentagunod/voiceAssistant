"""Bluetooth headsets: find them, connect them, and switch on their microphone.

A headset either plays music in high quality, or it works like a phone call with its microphone
on. Linux starts with music, so the microphone must be switched on first and off again later.
"""

import re
from dataclasses import dataclass

from voiceassist.audio.pipewire import Item, is_microphone, items, properties
from voiceassist.system import run_tool, wait_for

_ADDRESS = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")
_MICROPHONE_SERVICES = ("(0000111e-", "(00001108-")  # what headsets call a phone call
_ASK_SECONDS = 3
_CONNECT_SECONDS = 12
_SWITCH_SECONDS = 6


@dataclass(frozen=True)
class Headset:
    address: str
    name: str
    connected: bool


def is_address(text: str) -> bool:
    return bool(_ADDRESS.fullmatch(text))


def paired_headsets() -> list[Headset]:
    """Paired devices with a microphone, whether they are connected or not."""
    headsets = []
    listing = run_tool("bluetoothctl", "devices", "Paired", seconds=_ASK_SECONDS) or ""
    for line in listing.splitlines():
        word, _, rest = line.partition(" ")
        address, _, name = rest.partition(" ")
        if word != "Device" or not is_address(address):
            continue
        about = run_tool("bluetoothctl", "info", address, seconds=_ASK_SECONDS) or ""
        if any(service in about for service in _MICROPHONE_SERVICES):
            headsets.append(Headset(address, name or address, "Connected: yes" in about))
    return headsets


def connect(address: str) -> None:
    """Ask a paired headset to connect. Whether it did shows in HeadsetMode.find()."""
    if is_address(address):
        run_tool("bluetoothctl", "connect", address, seconds=_CONNECT_SECONDS)
        wait_for(lambda: _card(items(), address), _ASK_SECONDS)


class HeadsetMode:
    """Switches a headset from music to its microphone, and back again."""

    def __init__(self, address: str) -> None:
        self._address = address
        self._switched_card: int | None = None
        self._before = ""  # the profile to return to

    def find(self) -> str:
        """The node of its microphone, switched on if needed. "" while it is not connected."""
        found = items()
        card = _card(found, self._address)
        if node := _microphone(found, self._address):
            return node
        # Only once per connection: whoever switches it back to music meanwhile wants music.
        if card is None or card["id"] == self._switched_card:
            return ""
        self._switched_card = card["id"]
        profile = _microphone_profile(card)
        if profile is None:
            return ""
        self._before = _current_profile(card)
        _use_profile(card, profile["name"])
        return wait_for(lambda: _microphone(items(), self._address), _SWITCH_SECONDS) or ""

    def restore(self) -> None:
        """Return to music. Does nothing if the microphone was already on before."""
        card = _card(items(), self._address)
        if card and self._before:
            _use_profile(card, self._before)
        self._before = ""


def _card(found: list[Item], address: str) -> Item | None:
    for item in found:
        about = properties(item)
        if (
            about.get("media.class") == "Audio/Device"
            and about.get("api.bluez5.address") == address
        ):
            return item
    return None


def _microphone(found: list[Item], address: str) -> str:
    for item in filter(is_microphone, found):
        if properties(item).get("api.bluez5.address") == address:
            return properties(item).get("node.name", "")
    return ""


def _profiles(card: Item, kind: str) -> list[Item]:
    return ((card.get("info") or {}).get("params") or {}).get(kind) or []


def _current_profile(card: Item) -> str:
    return next((profile["name"] for profile in _profiles(card, "Profile")), "")


def _microphone_profile(card: Item) -> Item | None:
    """The best sounding profile with a microphone. CVSD is the old one, as bad as a phone."""
    usable = [
        profile
        for profile in _profiles(card, "EnumProfile")
        if profile.get("available") != "no"
        and any(isinstance(c, list) and c[0] == "Audio/Source" for c in profile.get("classes", []))
    ]
    return max(usable, key=lambda p: ("cvsd" not in p["name"], p.get("priority", 0)), default=None)


def _use_profile(card: Item, name: str) -> None:
    for profile in _profiles(card, "EnumProfile"):
        if profile["name"] == name:
            # Not saved: after a crash the headset is back to music at its next connection.
            change = f"{{ index: {int(profile['index'])}, save: false }}"
            run_tool("pw-cli", "set-param", str(int(card["id"])), "Profile", change)
            return
