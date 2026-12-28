"""Choosing the speaker for the voice, so that not everyone in the room has to hear it."""

import sounddevice

from voiceassist.audio.pipewire import (
    DeviceChoice,
    SoundDevice,
    default_sink,
    items,
    sinks,
    stream_to,
)

# How a choice is saved. Without PipeWire, it is the name of the device.
_SINK = "sink:"
_BLUETOOTH = "bluetooth:"
_BUFFER_SECONDS = 0.2  # Enough to go on while the computer is busy with something else.


def speaker_choices() -> list[DeviceChoice]:
    """What can be chosen now. A Bluetooth headset must be connected for that."""
    found = items()
    here = sinks(found)
    if not here:  # No PipeWire: use the names of the older sound system.
        devices = [d["name"] for d in sounddevice.query_devices() if d["max_output_channels"] > 0]
        return [DeviceChoice("", "System default"), *(DeviceChoice(d, d) for d in devices)]
    default = next((s.name for s in here if s.node == default_sink(found)), "")
    return [
        DeviceChoice("", f"System default ({default})" if default else "System default"),
        *(DeviceChoice(_key(s), f"{s.name} (Bluetooth)" if s.address else s.name) for s in here),
    ]


def open_speaker(key: str, rate: int, anywhere: bool = False) -> sounddevice.OutputStream:
    """A stream to the chosen speaker, and to no other one.

    If it is away, this raises a ConnectionError, or opens the default one with `anywhere`.
    """
    try:
        node = node_of(key)
        device = "pipewire" if node else key or None
        with stream_to(node, only_this=True):
            return _stream(rate, device)
    except (ConnectionError, ValueError, sounddevice.PortAudioError):
        if not key:
            raise
        if anywhere:
            return open_speaker("", rate)
        raise away() from None


def node_of(key: str) -> str:
    """The PipeWire node of a choice, or "" if it has none. A ConnectionError if it is away."""
    if not key.startswith((_SINK, _BLUETOOTH)):
        return ""
    if node := next((s.node for s in sinks() if _key(s) == key), ""):
        return node
    raise away()


def away() -> ConnectionError:
    return ConnectionError("The speaker for my voice isn't connected")


def _key(sink: SoundDevice) -> str:
    """The node of a Bluetooth headset changes when its microphone is switched on."""
    return _BLUETOOTH + sink.address if sink.address else _SINK + sink.node


def _stream(rate: int, device: str | None) -> sounddevice.OutputStream:
    return sounddevice.OutputStream(
        rate, channels=1, dtype="float32", device=device, latency=_BUFFER_SECONDS
    )
