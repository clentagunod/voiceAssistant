"""Text to speech with a local Piper voice."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import sounddevice
from piper_tts import PiperVoice, SynthesisConfig

from voiceassist.audio.beeps import Beep, sound_of
from voiceassist.audio.outputs import away, node_of, open_speaker

_BLOCKS_PER_SECOND = 20
_LOST_SECONDS = 0.1  # of silence. The sound system drops the end of what it plays, about 0.04.
_BEEP_RATE = 22_050
_LOOK_AGAIN = 0.005  # seconds
_GONE_AFTER = 2.0  # seconds in which nothing was played


class Speaker:
    def __init__(self, model_file: Path, chosen: Callable[[], str] = str) -> None:
        """`chosen` gives the key of the speaker to use; see outputs.py."""
        self._voice = PiperVoice.load(model_file)
        self._chosen = chosen
        self._turn = threading.Lock()
        self._is_hushed = threading.Event()

    def synthesize(self, text: str, speed: float, volume: float) -> tuple[np.ndarray, int]:
        pace = self._voice.config.length_scale  # what this voice was made for; more is slower
        config = SynthesisConfig(length_scale=pace / speed, volume=volume)
        chunks = list(self._voice.synthesize(text, config))
        if not chunks:
            return np.zeros(0, dtype=np.float32), 22_050
        audio = np.concatenate([chunk.audio_float_array for chunk in chunks])
        return audio.astype(np.float32), chunks[0].sample_rate

    def say(
        self, text: str, speed: float = 1.0, volume: float = 1.0, anywhere: bool = False
    ) -> None:
        """Speak and wait until finished. If something else is being said, that goes first.

        If the chosen speaker is away, this raises a ConnectionError. What may be heard `anywhere`
        then comes from the default one.
        """
        audio, rate = self.synthesize(text, speed, volume)
        if audio.size:
            self._play(audio, rate, anywhere)

    def beep(self, beep: Beep, volume: float = 1.0) -> None:
        self._play(volume * sound_of(beep, _BEEP_RATE), _BEEP_RATE)

    def check(self) -> None:
        """Raises a ConnectionError if the chosen speaker is away."""
        node_of(self._chosen())

    def hush(self) -> None:
        """Stop what is being said at once. For another thread."""
        self._is_hushed.set()

    def _play(self, audio: np.ndarray, rate: int, anywhere: bool = False) -> None:
        audio = np.append(audio, np.zeros(int(_LOST_SECONDS * rate), np.float32))
        block = rate // _BLOCKS_PER_SECOND
        with self._turn:
            stream = open_speaker(self._chosen(), rate, anywhere)
            self._is_hushed.clear()
            try:
                stream.start()
                empty = stream.write_available
                for start in range(0, audio.size, block):
                    self._wait_for_room(stream, block)
                    if self._is_hushed.is_set():
                        return
                    stream.write(audio[start : start + block])
                self._wait_for_room(stream, empty)
            except sounddevice.PortAudioError:
                if self._chosen():
                    raise away() from None
                raise
            finally:
                # stop() would wait for a speaker that was unplugged, and never return.
                stream.abort()
                stream.close()

    def _wait_for_room(self, stream: sounddevice.OutputStream, samples: int) -> None:
        """write() would wait by itself, but forever if the speaker was unplugged."""
        given_up_at = time.monotonic() + _GONE_AFTER
        while stream.write_available < samples and not self._is_hushed.is_set():
            if time.monotonic() > given_up_at:
                raise sounddevice.PortAudioError("The sound system doesn't play anything")
            time.sleep(_LOOK_AGAIN)
