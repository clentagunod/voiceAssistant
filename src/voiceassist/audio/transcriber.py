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
ENGLISH, FILIPINO = "en", "tl"  # what Whisper calls them
_NO_SPEECH = 0.6
_LOW_CONFIDENCE = -1.0
# Whisper sometimes repeats its hint over and over. Such text compresses far better than speech.
_REPETITIVE = 2.4
_WINDOW_SECONDS = 10
# The large model, which is the only one here that knows many languages, needs more. In a test with
# 50 Filipino sentences it got 20% of the words wrong with 10 s, 15% with 20 s, and 14% with 30 s.
_LARGE_WINDOW_SECONDS = 20
# More than anyone says in that time. It also stops endless repeats early.
_TOKENS_PER_SECOND = 6.4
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
        self.seconds = seconds

    def encode(self, features: np.ndarray) -> Any:
        return super().encode(features[..., : round(self.seconds * _FRAMES_PER_SECOND)])


class Transcriber:
    """Runs on the graphics card if asked to, and on the processor when that is not possible."""

    def __init__(
        self,
        model_folder: Path,
        threads: int,
        hardware: bool = False,
        notify: Callable[[str], None] = lambda _: None,
        spoken: Sequence[str] = (ENGLISH,),
    ) -> None:
        """`spoken` are the languages of dictation and notes. Commands are read as English."""
        self._folder = model_folder
        self._spoken = tuple(spoken)
        self._threads = threads
        self._notify = notify
        self._hint = ""
        self._short_hint = ""
        self._is_resting = False
        self.certainty = 0.0  # about the words that it wrote last: 0 is sure, and -1 is a guess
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
        model = ShortWindowWhisper(
            self._folder,
            _WINDOW_SECONDS,
            device=device,
            compute_type=numbers,
            cpu_threads=self._threads,
        )
        if model.model.is_multilingual:
            model.seconds = _LARGE_WINDOW_SECONDS
        return model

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
        if self.knows_filipino:
            return self._run(audio, "", beam_size=1, language=self._language_of(audio))
        return self._run(audio, "" if _is_long(audio) else self._short_hint, beam_size=1)

    def plain(self, audio: np.ndarray) -> str:
        """Whatever is said, without expecting anything."""
        return self._run(audio, "", beam_size=5)

    def written(self, audio: np.ndarray) -> str:
        """The same for dictation and notes, so in the language that was spoken."""
        return self._run(audio, "", beam_size=5, language=self._language_of(audio))

    @property
    def knows_filipino(self) -> bool:
        """Whether it is spoken here, and this model understands it. Most models don't."""
        return FILIPINO in self._spoken and self._model.model.is_multilingual

    def filipino(self, audio: np.ndarray) -> str:
        """What was said if it sounds like Filipino, and otherwise nothing."""
        if not self.knows_filipino or self._sounds_like(audio) != FILIPINO:
            return ""
        return self._run(audio, "", beam_size=5, language=FILIPINO)

    def spelling(self, audio: np.ndarray) -> str:
        """For single letters, which Whisper would otherwise take for words."""
        return self._run(audio, _SPELLING, beam_size=5)

    def rest(self) -> None:
        """Leave the graphics card until the next sentence, which then takes 0.1 s longer."""
        if self.on_gpu and not self._is_resting:
            self._model.model.unload_model(to_cpu=True)
            self._is_resting = True

    def _language_of(self, audio: np.ndarray) -> str:
        if not self.knows_filipino:
            return ENGLISH
        return FILIPINO if self._spoken == (FILIPINO,) else self._sounds_like(audio)

    def _sounds_like(self, audio: np.ndarray) -> str:
        """English or Filipino. Whisper knows 98 more, but nobody speaks those here."""

        def ask() -> str:
            chances = dict(self._model.detect_language(self._end_of(audio))[2])
            return max((ENGLISH, FILIPINO), key=lambda language: chances.get(language, 0))

        return self._safely(ask)

    def _run(self, audio: np.ndarray, hint: str, beam_size: int, language: str = ENGLISH) -> str:
        return self._safely(lambda: self._read(audio, hint, beam_size, language))

    def _safely(self, use: Callable[[], str]) -> str:
        """Use the model, and move to the processor if the card fails."""
        try:
            if self._is_resting:
                self._model.model.load_model()
                self._is_resting = False
            return use()
        except RuntimeError as error:
            if not self.on_gpu:
                raise
            # The card can stop working at any time: after sleep, or when its memory is full.
            self._leave_gpu(error)
            return use()

    def _read(self, audio: np.ndarray, hint: str, beam_size: int, language: str = ENGLISH) -> str:
        segments, _ = self._model.transcribe(
            self._end_of(audio),
            language=language,
            beam_size=beam_size,
            temperature=0.0,
            initial_prompt=hint or None,
            condition_on_previous_text=False,
            without_timestamps=True,
            max_new_tokens=round(self._model.seconds * _TOKENS_PER_SECOND),
        )
        kept = [
            segment
            for segment in segments
            if segment.no_speech_prob < _NO_SPEECH
            and segment.avg_logprob > _LOW_CONFIDENCE
            and segment.compression_ratio < _REPETITIVE
        ]
        self.certainty = min((segment.avg_logprob for segment in kept), default=0.0)
        return " ".join(segment.text.strip() for segment in kept).strip()

    def _end_of(self, audio: np.ndarray) -> np.ndarray:
        return audio[-round(self._model.seconds * SAMPLE_RATE) :]


def _is_long(audio: np.ndarray) -> bool:
    return len(audio) > _LONG_SECONDS * SAMPLE_RATE
