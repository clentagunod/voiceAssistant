"""Asks PipeWire, the sound system of current Linux desktops, which microphones and speakers there
are, and tells it which one a stream is for."""

import contextlib
import json
import os
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from voiceassist.system import run_tool

Item = dict[str, Any]
_opening = threading.Lock()  # The voice and the microphone are opened on different threads.


@dataclass(frozen=True)
class SoundDevice:
    """A microphone or a speaker that is there right now."""

    node: str  # what PipeWire calls it
    name: str  # what people call it
    address: str = ""  # only for Bluetooth


@dataclass(frozen=True)
class DeviceChoice:
    """A microphone or a speaker that can be chosen in Settings."""

    key: str  # what the setting is set to, "" for the default one
    name: str
    is_here: bool = True


def items() -> list[Item]:
    """Everything PipeWire knows about: sound cards, microphones, streams. Empty without it."""
    try:
        found = json.loads(run_tool("pw-dump") or "[]")
    except json.JSONDecodeError:
        return []
    return [item for item in found if isinstance(item.get("info"), dict) or "metadata" in item]


def properties(item: Item) -> Item:
    return (item.get("info") or {}).get("props") or {}


def is_microphone(item: Item) -> bool:
    return str(properties(item).get("media.class")).startswith("Audio/Source")


def sources(found: list[Item] | None = None) -> list[SoundDevice]:
    """The microphones."""
    return _devices(items() if found is None else found, is_microphone, ("microphone",))


def sinks(found: list[Item] | None = None) -> list[SoundDevice]:
    """The speakers and headphones."""
    clear = ("speaker", "headphone", "hdmi")
    return _devices(items() if found is None else found, _is_speaker, clear)


def _is_speaker(item: Item) -> bool:
    return str(properties(item).get("media.class")).startswith("Audio/Sink")


def _devices(
    found: list[Item], fits: Callable[[Item], bool], clear: tuple[str, ...]
) -> list[SoundDevice]:
    """`clear` are words that say enough about a device without the name of its sound card."""
    cards = {item["id"]: properties(item).get("device.description", "") for item in found}
    result = []
    for item in filter(fits, found):
        about = properties(item)
        node, name = about.get("node.name", ""), about.get("node.description", "")
        # "Family 17h/19h HD Audio Controller Digital Microphone": the end says enough.
        short = name.removeprefix(cards.get(about.get("device.id")) or "").strip()
        is_clear = any(word in short.lower() for word in clear)
        address = about.get("api.bluez5.address", "")
        result.append(SoundDevice(node, short if is_clear else name, address))
    return result


def is_here(node: str) -> bool:
    """Whether this microphone is still there. A much quicker look than items()."""
    return bool(node) and f'node.name = "{node}"' in (run_tool("pw-cli", "info", node) or "")


def default_source(found: list[Item]) -> str:
    """The node of the microphone that is used when none is chosen."""
    return _default(found, "default.audio.source")


def default_sink(found: list[Item]) -> str:
    """The same for the speaker."""
    return _default(found, "default.audio.sink")


def _default(found: list[Item], key: str) -> str:
    for item in found:
        for entry in item.get("metadata") or []:
            if entry.get("key") == key and isinstance(entry["value"], dict):
                return entry["value"].get("name", "")
    return ""


@contextlib.contextmanager
def stream_to(node: str, only_this: bool) -> Iterator[None]:
    """Open a stream in here to connect it with this node, or with the default one if it is "".

    If the node is unplugged, the default one takes over, unless `only_this` is set.
    """
    with _opening:
        if not node:
            yield
            return
        options = {"target.object": node, "node.dont-reconnect": only_this}
        before = os.environ.get("PIPEWIRE_ALSA")
        os.environ["PIPEWIRE_ALSA"] = json.dumps(options)
        try:
            yield
        finally:
            del os.environ["PIPEWIRE_ALSA"]
            if before is not None:
                os.environ["PIPEWIRE_ALSA"] = before
