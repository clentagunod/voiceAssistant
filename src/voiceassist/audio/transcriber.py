"""Speech to text with Whisper, running locally."""

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from faster_whisper import WhisperModel

from voiceassist.audio.gpu import load_library

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
_NO_SPEECH = 0.6
_LOW_CONFIDENCE = -1.0
# Whisper sometimes repeats its hint over and over. Such text compresses far better than speech.
_REPETITIVE = 2.4
_MAX_TOKENS = 64  # more than anyone says in one command; also stops endless repeats early
_WINDOW_SECONDS = 10
_FRAMES_PER_SECOND = 100
# A hint helps with the name in a short command. In a long sentence it does harm: Whisper then
# wrote nothing at all for one in five of them, and lost none without a hint.
_LONG_SECONDS = 5
# With fewer examples of "capital", it left that word out in front of one letter in eight.
_SPELLING = (
    "Capital A. Capital R. Small s. Capital H. B. C as in cat. Bravo. Dot. At sign. Underscore. "
    "Seven."
)


class ShortWindowWhisper(WhisperModel):
    """Whisper normally pads every clip to 30 s and processes all of it.

    Commands are short, so only the first `seconds` are encoded. On a Ryzen 5 7535HS, 10 s
    instead of 30 cut each command from about 1.8 s to 0.45 s with the same transcripts.
    """

    def __init__(self, folder: Path, seconds: float, **options: Any) -> None:
        super().__init__(str(folder), local_files_only=True, **options)
        self._window = round(seconds * _FRAMES_PER_SECOND)

    def encode(self, features: np.ndarray) -> Any:
        return super().encode(features[..., : self._window])


class Transcriber:
    """Runs on the graphics card if asked to, and on the processor when that is not possible."""

    def __init__(
        self,
        model_folder: Path,
        threads: int,
        hardware: bool = False,
        notify: Callable[[str], None] = lambda _: None,
    ) -> None:
        self._folder = model_folder
        self._threads = threads
        self._notify = notify
        self._hint = ""
        self._short_hint = ""
        self._is_resting = False
        self.on_gpu = hardware
        if not hardware:
            self._model = self._load("cpu", "int8")
            return
        try:
            load_library()
            self._model = self._load("cuda", "int8_float16")
            # Its first use is slow, and the only way to find out whether the card really works.
            self._read(np.zeros(SAMPLE_RATE, np.float32), "", beam_size=5)
        except (RuntimeError, ValueError) as error:
            self._leave_gpu(error)

    def _load(self, device: str, numbers: str) -> WhisperModel:
        return ShortWindowWhisper(
            self._folder,
            _WINDOW_SECONDS,
            device=device,
            compute_type=numbers,
            cpu_threads=self._threads,
        )

    def _leave_gpu(self, reason: Exception) -> None:
        log.warning("Speech recognition moves to the processor: %s", reason)
        self.on_gpu = self._is_resting = False
        self._model = None  # Free the card's memory before loading the model again.
        self._model = self._load("cpu", "int8")
        self._notify(f"{str(reason).rstrip('.')}. Using Software instead, which is slower.")

    def set_expected_phrases(self, name: str, phrases: Sequence[str]) -> None:
        """What expecting() should prefer when unsure."""
        self._short_hint = f"{name}."
        self._hint = " ".join(f"{name}, {phrase}." for phrase in [*phrases][:30])

    def __call__(self, audio: np.ndarray) -> str:
        return self._run(audio, "" if _is_long(audio) else self._short_hint, beam_size=5)

    def expecting(self, audio: np.ndarray) -> str:
        """A second opinion that expects a command. Only trust it if the first one agrees:
        with so many phrases as a hint, Whisper writes them down even if nobody said them."""
        return self._run(audio, self._short_hint if _is_long(audio) else self._hint, beam_size=5)

    def preview(self, audio: np.ndarray) -> str:
        """Faster and slightly less accurate, for showing words while someone still speaks."""
        return self._run(audio, "" if _is_long(audio) else self._short_hint, beam_size=1)

    def plain(self, audio: np.ndarray) -> str:
        """For dictation: whatever is said, without expecting anything."""
        return self._run(audio, "", beam_size=5)

    def spelling(self, audio: np.ndarray) -> str:
        """For single letters, which Whisper would otherwise take for words."""
        return self._run(audio, _SPELLING, beam_size=5)

    def rest(self) -> None:
        """Leave the graphics card until the next sentence, which then takes 0.1 s longer."""
        if self.on_gpu and not self._is_resting:
            self._model.model.unload_model(to_cpu=True)
            self._is_resting = True

    def _run(self, audio: np.ndarray, hint: str, beam_size: int) -> str:
        try:
            if self._is_resting:
                self._model.model.load_model()
                self._is_resting = False
            return self._read(audio, hint, beam_size)
        except RuntimeError as error:
            if not self.on_gpu:
                raise
            # The card can stop working at any time: after sleep, or when its memory is full.
            self._leave_gpu(error)
            return self._read(audio, hint, beam_size)

    def _read(self, audio: np.ndarray, hint: str, beam_size: int) -> str:
        audio = audio[-_WINDOW_SECONDS * SAMPLE_RATE :]
        segments, _ = self._model.transcribe(
            audio,
            language="en",
            beam_size=beam_size,
            temperature=0.0,
            initial_prompt=hint or None,
            condition_on_previous_text=False,
            without_timestamps=True,
            max_new_tokens=_MAX_TOKENS,
        )
        kept = [
            segment.text.strip()
            for segment in segments
            if segment.no_speech_prob < _NO_SPEECH
            and segment.avg_logprob > _LOW_CONFIDENCE
            and segment.compression_ratio < _REPETITIVE
        ]
        return " ".join(kept).strip()


def _is_long(audio: np.ndarray) -> bool:
    return len(audio) > _LONG_SECONDS * SAMPLE_RATE
