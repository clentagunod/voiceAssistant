"""Asks PipeWire, the sound system of current Linux desktops, which microphones there are."""

import json
from dataclasses import dataclass
from typing import Any

from voiceassist.system import run_tool

Item = dict[str, Any]


@dataclass(frozen=True)
class Source:
    """A microphone that is there right now."""

    node: str  # what PipeWire calls it
    name: str  # what people call it
    address: str = ""  # only for Bluetooth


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


def sources(found: list[Item] | None = None) -> list[Source]:
    found = items() if found is None else found
    cards = {item["id"]: properties(item).get("device.description", "") for item in found}
    result = []
    for item in filter(is_microphone, found):
        about = properties(item)
        node, name = about.get("node.name", ""), about.get("node.description", "")
        # "Family 17h/19h HD Audio Controller Digital Microphone": the end says enough.
        short = name.removeprefix(cards.get(about.get("device.id")) or "").strip()
        address = about.get("api.bluez5.address", "")
        result.append(Source(node, short if "microphone" in short.lower() else name, address))
    return result


def is_here(node: str) -> bool:
    """Whether this microphone is still there. A much quicker look than items()."""
    return bool(node) and f'node.name = "{node}"' in (run_tool("pw-cli", "info", node) or "")


def default_source(found: list[Item]) -> str:
    """The node of the microphone that is used when none is chosen."""
    for item in found:
        for entry in item.get("metadata") or []:
            if entry.get("key") == "default.audio.source" and isinstance(entry["value"], dict):
                return entry["value"].get("name", "")
    return ""
