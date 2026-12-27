"""Learns a voice from a few sentences read aloud."""

import queue
from collections.abc import Callable, Iterator

import numpy as np

from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.audio.voiceprint import trim_silence
from voiceassist.core.assistant import Listener, Splitter
from voiceassist.core.recognition import VOICE_MODEL, Voiceprint
from voiceassist.storage.database import SavedVoice

# Commands are included because a voice is recognized best on words it was learned from.
SENTENCES = (
    "Good morning class, please take your seats and open your notebooks.",
    "Next slide please, and then go back to the previous slide.",
    "Open our lesson today and start the presentation.",
    "The quick brown fox jumps over the lazy dog near the river.",
    "Go to the first slide, then close the presentation.",
    "Who can tell me what we learned about plants yesterday?",
)
PAUSE_MS = 900  # longer than for commands, so a breath between words does not split a sentence

_SHORTEST_SECONDS = 1.3
_TOO_QUIET = 0.004
_TOO_LOUD = 0.99
_LOUD_SHARE = 0.01
_SAME_PERSON = 0.5


class Enrollment:
    """Keeps only sentences that are long, clear and from one person."""

    def __init__(self, voiceprint: Voiceprint) -> None:
        self._voiceprint = voiceprint
        self._prints: list[np.ndarray] = []

    @property
    def accepted(self) -> int:
        return len(self._prints)

    @property
    def is_complete(self) -> bool:
        return self.accepted >= len(SENTENCES)

    @property
    def sentence(self) -> str:
        """What to read next."""
        return SENTENCES[min(self.accepted, len(SENTENCES) - 1)]

    def add(self, audio: np.ndarray) -> str:
        """Learn from one sentence. Returns what to do differently, or "" if it was good."""
        if self.is_complete:
            return ""
        speech = trim_silence(audio)
        if speech.size < _SHORTEST_SECONDS * SAMPLE_RATE:
            return "That was too short. Please read the whole sentence."
        if np.sqrt(np.mean(np.square(speech))) < _TOO_QUIET:
            return "That was very quiet. Move closer to the microphone and read it again."
        if np.mean(np.abs(speech) >= _TOO_LOUD) > _LOUD_SHARE:
            return "That was too loud. Move back a little and read it again."
        vector = self._voiceprint(speech)
        if vector is None:
            return "I couldn't hear that well. Please read it again."
        if self._prints and vector @ self._average() < _SAME_PERSON:
            return "That sounded like someone else. Please read it again on your own."
        self._prints.append(vector)
        return ""

    def result(self, name: str) -> SavedVoice:
        return SavedVoice(name, VOICE_MODEL, self._average().astype(np.float32).tobytes())

    def _average(self) -> np.ndarray:
        mean = np.mean(self._prints, axis=0)
        return mean / np.linalg.norm(mean)


def spoken_sentences(
    microphone: Listener, splitter: Splitter, stopped: Callable[[], bool]
) -> Iterator[np.ndarray]:
    """Yield each sentence as it ends, until stopped() or the microphone is gone."""
    while not stopped():
        try:
            frame = microphone.frames.get(timeout=0.1)
        except queue.Empty:
            if not microphone.is_active:
                return
            continue
        sentence = splitter.feed(frame)
        if sentence is not None:
            yield sentence
