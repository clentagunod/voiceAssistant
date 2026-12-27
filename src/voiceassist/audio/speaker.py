"""Text to speech with a local Piper voice."""

import threading
from pathlib import Path

import numpy as np
import sounddevice
from piper_tts import PiperVoice, SynthesisConfig

_BLOCKS_PER_SECOND = 20
_LOST_SECONDS = 0.1  # of silence. The sound system drops the end of what it plays, about 0.04.


class Speaker:
    def __init__(self, model_file: Path) -> None:
        self._voice = PiperVoice.load(model_file)
        self._turn = threading.Lock()
        self._is_hushed = threading.Event()

    def synthesize(self, text: str, speed: float, volume: float) -> tuple[np.ndarray, int]:
        config = SynthesisConfig(length_scale=1 / speed, volume=volume)
        chunks = list(self._voice.synthesize(text, config))
        if not chunks:
            return np.zeros(0, dtype=np.float32), 22_050
        audio = np.concatenate([chunk.audio_float_array for chunk in chunks])
        return audio.astype(np.float32), chunks[0].sample_rate

    def say(self, text: str, speed: float = 1.0, volume: float = 1.0) -> None:
        """Speak and wait until finished. If something else is being said, that goes first."""
        audio, rate = self.synthesize(text, speed, volume)
        if not audio.size:
            return
        audio = np.append(audio, np.zeros(int(_LOST_SECONDS * rate), np.float32))
        block = rate // _BLOCKS_PER_SECOND
        with self._turn, sounddevice.OutputStream(rate, channels=1, dtype="float32") as stream:
            self._is_hushed.clear()
            for start in range(0, audio.size, block):
                if self._is_hushed.is_set():
                    stream.abort()
                    return
                stream.write(audio[start : start + block])

    def hush(self) -> None:
        """Stop what is being said at once. For another thread."""
        self._is_hushed.set()
