"""Choosing a microphone, and carrying on when it is unplugged or its battery is empty."""

import contextlib
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import sounddevice

from voiceassist.audio.bluetooth import HeadsetMode, connect, is_address, paired_headsets
from voiceassist.audio.pipewire import default_source, is_here, items, sources
from voiceassist.audio.recorder import Microphone, list_microphones

# How a choice is saved. Anything else is a device name from an older version of this app.
_SOURCE = "source:"
_BLUETOOTH = "bluetooth:"
_LOOK_SECONDS = 5


@dataclass(frozen=True)
class MicrophoneChoice:
    key: str  # what the setting is set to
    name: str
    is_here: bool = True


def microphone_choices() -> list[MicrophoneChoice]:
    """What can be chosen now, including paired headsets that are switched off."""
    found = items()
    here = sources(found)
    if not here:  # No PipeWire: use the names of the older sound system.
        return [
            MicrophoneChoice("", "System default"),
            *(MicrophoneChoice(name, name) for name in list_microphones()),
        ]
    default = next((s.name for s in here if s.node == default_source(found)), "")
    return [
        MicrophoneChoice("", f"System default ({default})" if default else "System default"),
        *(MicrophoneChoice(_SOURCE + s.node, s.name) for s in here if not s.address),
        *(
            MicrophoneChoice(
                _BLUETOOTH + headset.address, f"{headset.name} (Bluetooth)", headset.connected
            )
            for headset in paired_headsets()
        ),
    ]


def node_of(key: str) -> str:
    """The PipeWire node of a saved choice. "" for the default one, and while it is away."""
    node, address = key.removeprefix(_SOURCE), key.removeprefix(_BLUETOOTH)
    return next((s.node for s in sources() if key and (s.node == node or s.address == address)), "")


def make_microphone(
    key: str,
    *,
    keep_listening: bool = False,
    connect_headset: bool = True,
    notify: Callable[[str], None] = lambda _: None,
    later: Callable[[Callable[[], None]], None] | None = None,
) -> "Microphone | ChosenMicrophone":
    """The microphone for a saved choice. See ChosenMicrophone for the other arguments."""
    if key.startswith(_BLUETOOTH) and is_address(address := key.removeprefix(_BLUETOOTH)):
        name = next((h.name for h in paired_headsets() if h.address == address), "The headset")
        mode = HeadsetMode(address)
        prepare = (lambda: connect(address)) if connect_headset else None
        return ChosenMicrophone(
            name, mode.find, prepare, mode.restore, keep_listening, notify, later
        )
    if key.startswith(_SOURCE):
        node = key.removeprefix(_SOURCE)
        name = next((s.name for s in sources() if s.node == node), "The chosen microphone")

        def find() -> str:
            return node if any(s.node == node for s in sources()) else ""

        return ChosenMicrophone(name, find, None, None, keep_listening, notify, later)
    return Microphone(key)


class ChosenMicrophone:
    """Uses the chosen microphone while it is there, and can use the default one while it isn't.

    find()   gives its PipeWire node, or "" while it is away.
    later()  runs something on the thread that uses this object. Sound streams must not be opened
             on two threads at once, so the thread that watches the microphone only looks.
    """

    def __init__(
        self,
        name: str,
        find: Callable[[], str],
        prepare: Callable[[], None] | None,
        restore: Callable[[], None] | None,
        keep_listening: bool,
        notify: Callable[[str], None],
        later: Callable[[Callable[[], None]], None] | None,
    ) -> None:
        self._name = name
        self._find = find
        self._prepare = prepare
        self._restore = restore
        self._keep_listening = keep_listening
        self._notify = notify
        self._later = later
        self._node = ""
        self._lost = False
        self._closing = threading.Event()
        self._watcher = threading.Thread(target=self._watch, name="microphone", daemon=True)

    @property
    def frames(self) -> queue.Queue[np.ndarray]:
        return self._stream.frames

    @property
    def level(self) -> float:
        return self._stream.level

    @property
    def is_active(self) -> bool:
        return self._stream.is_active and not self._lost

    def clear(self) -> None:
        self._stream.clear()

    def __enter__(self) -> "ChosenMicrophone":
        self._node = self._find()
        if not self._node and self._prepare:
            self._prepare()
            self._node = self._find()
        if not self._node:
            if not self._keep_listening:
                raise ConnectionError(f"{self._name} isn't connected")
            self._notify(f"{self._name} isn't connected. Using the default microphone until it is.")
        try:
            self._stream = self._open()
        except BaseException:
            self._go_back()
            raise
        if self._later:
            self._watcher.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._closing.set()
        if self._watcher.is_alive():
            self._watcher.join(_LOOK_SECONDS * 3)
        self._stream.__exit__()
        self._go_back()

    def _go_back(self) -> None:
        if self._restore:
            self._restore()

    def _open(self) -> Microphone:
        return Microphone(node=self._node, only_this=not self._keep_listening).__enter__()

    def _reopen(self) -> None:
        # The new one first: if that fails, the one in use still works.
        with contextlib.suppress(sounddevice.PortAudioError):
            stream = self._open()
            self._stream, old = stream, self._stream
            old.__exit__()

    def _watch(self) -> None:
        while not self._closing.wait(_LOOK_SECONDS):
            if is_here(self._node):
                continue
            node = self._find()
            if node == self._node:
                continue
            self._node = node
            if node:
                self._later(self._reopen)
                self._notify(f"{self._name} is back.")
            elif self._keep_listening:  # PipeWire has already moved to the default microphone.
                self._notify(
                    f"{self._name} was disconnected. Using the default microphone until it's back."
                )
            else:
                self._lost = True
                return
