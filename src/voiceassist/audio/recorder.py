"""Microphone input, split into spoken sentences."""

import contextlib
import json
import os
import queue
from collections import deque
from collections.abc import Callable, Iterator
from typing import Any

import numpy as np
import sounddevice
from faster_whisper.vad import get_vad_model

from voiceassist.audio.transcriber import SAMPLE_RATE

FRAME = 512  # samples, 32 ms: the size the speech detector expects
_BLOCK = 2 * FRAME  # how much the sound system delivers at once
_CONTEXT = 64
_SPEECH_START = 0.5
_SPEECH_END = 0.35
_MIN_SPEECH_FRAMES = 6  # about 0.2 s; shorter sounds are clicks and coughs
_QUIET_DB = -52.0
_LOUD_DB = -18.0
_LEAD_IN_FRAMES = 10  # keep 0.3 s before speech so the first sound is not cut off
_MAX_FRAMES = 8 * SAMPLE_RATE // FRAME  # commands are short; keep only the last 8 s
_CUT_WITHIN = 2 * SAMPLE_RATE // FRAME  # long speech is cut at the quietest moment of the last 2 s


class SpeechDetector:
    """Silero VAD (bundled with faster-whisper), fed with the sound as it comes in."""

    def __init__(self) -> None:
        self._session = get_vad_model().session
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros(_CONTEXT, dtype=np.float32)

    def __call__(self, frames: np.ndarray) -> np.ndarray:
        """How likely each row is speech. Several rows at once take half as much power."""
        sound = np.concatenate([self._context, frames.ravel()]).astype(np.float32)
        windows = np.lib.stride_tricks.sliding_window_view(sound, _CONTEXT + FRAME)[::FRAME]
        output, self._h, self._c = self._session.run(
            None, {"input": np.ascontiguousarray(windows), "h": self._h, "c": self._c}
        )
        self._context = sound[-_CONTEXT:]
        return np.ravel(output)


class SentenceSplitter:
    """Collects sound while someone speaks and returns the sentence after a pause.

    Of long speech only the end is kept, unless `keep_all` is set. Then it arrives in parts.
    """

    def __init__(self, detect: Callable[[np.ndarray], np.ndarray], pause_ms: int) -> None:
        self._detect = detect
        self.keep_all = False
        self._pause_frames = max(1, round(pause_ms * SAMPLE_RATE / 1000 / FRAME))
        self.reset()

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def so_far(self) -> np.ndarray | None:
        """The unfinished sentence, or None if nobody is speaking or there is a pause."""
        if not self._speaking or self._quiet_frames:
            return None
        return np.concatenate(self._frames)

    def reset(self) -> None:
        self._frames: deque[np.ndarray] = deque(maxlen=_LEAD_IN_FRAMES)
        self._speaking = False
        self._speech_frames = 0
        self._quiet_frames = 0
        if isinstance(self._detect, SpeechDetector):
            self._detect.reset()

    def feed(self, sound: np.ndarray) -> np.ndarray | None:
        """Take one or more frames, less than the shortest pause. Gives what ended in them."""
        frames = sound.reshape(-1, FRAME)
        ended = [self._add(*pair) for pair in zip(frames, self._detect(frames), strict=True)]
        return next((sentence for sentence in ended if sentence is not None), None)

    def _add(self, frame: np.ndarray, probability: float) -> np.ndarray | None:
        self._frames.append(frame)
        if not self._speaking:
            if probability >= _SPEECH_START:
                self._speaking = True
                self._speech_frames = 1
                self._quiet_frames = 0
                self._frames = deque(self._frames, maxlen=_MAX_FRAMES)
            return None

        if probability >= _SPEECH_END:
            self._speech_frames += 1
            self._quiet_frames = 0
            return self._cut() if self.keep_all and len(self._frames) == _MAX_FRAMES else None
        self._quiet_frames += 1
        if self._quiet_frames < self._pause_frames:
            return None
        long_enough = self._speech_frames >= _MIN_SPEECH_FRAMES
        sentence = np.concatenate(self._frames)
        self.reset()
        return sentence if long_enough else None

    def _cut(self) -> np.ndarray:
        """The speech so far, up to the quietest moment. What follows starts the next part."""
        frames = list(self._frames)
        power = [float(np.mean(np.square(frame))) for frame in frames[-_CUT_WITHIN:]]
        end = len(frames) - _CUT_WITHIN + int(np.argmin(power)) + 1
        self._frames = deque(frames[end:], maxlen=_MAX_FRAMES)
        return np.concatenate(frames[:end])


def loudness(samples: np.ndarray) -> float:
    """How loud the samples sound, from 0 (quiet room) to 1 (clear, close speech)."""
    power = float(np.mean(np.square(samples))) if samples.size else 0.0
    decibels = 10 * np.log10(max(power, 1e-10))
    return float(np.clip((decibels - _QUIET_DB) / (_LOUD_DB - _QUIET_DB), 0, 1))


@contextlib.contextmanager
def _pipewire_options(options: dict[str, Any]) -> Iterator[None]:
    """PipeWire reads these while a stream is being opened."""
    before = os.environ.get("PIPEWIRE_ALSA")
    os.environ["PIPEWIRE_ALSA"] = json.dumps(options)
    try:
        yield
    finally:
        del os.environ["PIPEWIRE_ALSA"]
        if before is not None:
            os.environ["PIPEWIRE_ALSA"] = before


class Microphone:
    """Delivers the sound through a queue, 64 ms at a time. Use it as a context manager.

    device     a name from list_microphones(), or "" for the default.
    node       a PipeWire microphone instead. If it is unplugged, the default one takes over,
    only_this  unless this is set. Then there is silence.
    """

    def __init__(self, device: str = "", node: str = "", only_this: bool = False) -> None:
        # About 30 s of room, so audio spoken while Whisper is busy is not lost.
        self.frames: queue.Queue[np.ndarray] = queue.Queue(maxsize=500)
        self._newest = np.zeros(0, np.float32)
        options = {"target.object": node, "node.dont-reconnect": only_this}
        with _pipewire_options(options) if node else contextlib.nullcontext():
            self._stream = sounddevice.InputStream(
                samplerate=SAMPLE_RATE,
                blocksize=_BLOCK,
                channels=1,
                dtype="float32",
                device="pipewire" if node else device or None,
                callback=self._receive,
            )

    @property
    def level(self) -> float:
        """How loud it is right now, from 0 to 1. It stays live while Whisper works."""
        return loudness(self._newest)

    def _receive(self, data: np.ndarray, _count: int, _time: Any, _status: Any) -> None:
        # This runs 16 times a second, day and night, so it does as little as possible.
        self._newest = data[:, 0].copy()
        # Dropping audio is better than blocking the sound system.
        with contextlib.suppress(queue.Full):
            self.frames.put_nowait(self._newest)

    def clear(self) -> None:
        while True:
            try:
                self.frames.get_nowait()
            except queue.Empty:
                return

    @property
    def is_active(self) -> bool:
        return self._stream.active

    def __enter__(self) -> "Microphone":
        self._stream.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stream.close()


def list_microphones() -> list[str]:
    return [d["name"] for d in sounddevice.query_devices() if d["max_input_channels"] > 0]
