"""Decides whether a voice belongs to someone who may give commands.

A room and its microphone make everyone in it sound a little alike, so asking only "how similar
is this to the saved voice?" lets strangers in. Each voice is therefore also compared with
reference voices from many rooms. What counts is how much closer it is to the saved voice.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from voiceassist.core.settings import SettingError
from voiceassist.storage.database import Database

VOICE_MODEL = "wespeaker-resnet34"  # saved with each voice; see SavedVoice.model
LIMITS = {"relaxed": 2.4, "balanced": 3.1, "strict": 4.0}
_SHORT_ANSWER_LIMIT = 1.5
_MORE_VOICES = 0.8  # with every saved voice, a stranger has one more chance to sound like one
_CLOSEST = 75  # reference voices to compare with: those from the most similar rooms

_REFERENCE_FILE = Path(__file__).with_name("reference_voices.npy")

Voiceprint = Callable[[np.ndarray], np.ndarray | None]


def load_reference_voices() -> np.ndarray:
    """Voiceprints of 66 volunteers from LibriSpeech, each in three kinds of rooms."""
    return np.load(_REFERENCE_FILE).astype(np.float32)


@dataclass(frozen=True)
class Recognized:
    """The saved voice that fits best. Only an accepted one may give commands."""

    name: str = ""
    match: float = 0.0  # 0 to 1, where 0.5 is just enough for "balanced"
    accepted: bool = False
    is_sure: bool = False  # also without being lenient about a short answer

    def __str__(self) -> str:
        if self.accepted:
            return f"This is {self.name} ({self.match:.0%} match). Commands work."
        if self.name:
            return f"Ignored. The closest saved voice is {self.name}, but only {self.match:.0%}."
        return "Too short to tell. Please say a whole sentence."


class VoiceCheck:
    def __init__(self, database: Database, voiceprint: Voiceprint, reference: np.ndarray) -> None:
        self._database = database
        self._voiceprint = voiceprint
        self._average = reference.mean(axis=0)
        self._reference = self._centered(reference)
        self.reload()

    def reload(self) -> None:
        """Use the saved voices and the strictness as they are now."""
        voices = [v for v in self._database.voices() if v.enabled and v.model == VOICE_MODEL]
        self._names = [voice.name for voice in voices]
        prints = np.array([np.frombuffer(voice.print, dtype=np.float32) for voice in voices])
        self._owners = self._centered(prints.reshape(len(voices), self._average.size))
        self._usual = self._closeness_to_others(self._owners)
        self._limit = LIMITS[self._database.get("recognition.strictness")]
        self._extra = _MORE_VOICES * np.log(max(1, len(voices)))

    def require_a_voice(self) -> None:
        if not self._names:
            raise SettingError(
                "Voice Recognition is on, but no saved voice is switched on. "
                "Add your voice in Settings, or choose General."
            )

    def __call__(self, audio: np.ndarray, short_answer: bool = False) -> Recognized:
        """Say who is speaking. A "yes" is too short to be sure about, so it needs less proof."""
        vector = self._voiceprint(audio) if self._names else None
        if vector is None:
            return Recognized()
        voice = self._centered(vector[None])
        mean, spread = self._closeness_to_others(voice)
        usual_mean, usual_spread = self._usual
        similar = self._owners @ voice[0]
        scores = ((similar - usual_mean) / usual_spread + (similar - mean) / spread) / 2
        best = int(np.argmax(scores))
        score = scores[best] - self._extra
        limit = min(self._limit, _SHORT_ANSWER_LIMIT) if short_answer else self._limit
        match = float(1 / (1 + np.exp(LIMITS["balanced"] - score)))
        return Recognized(
            self._names[best], match, bool(score >= limit), bool(score >= self._limit)
        )

    def _centered(self, prints: np.ndarray) -> np.ndarray:
        """Remove what all voices have in common."""
        moved = prints.astype(np.float64) - self._average
        return moved / np.linalg.norm(moved, axis=1, keepdims=True)

    def _closeness_to_others(self, prints: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        closest = np.sort(prints @ self._reference.T, axis=1)[:, -_CLOSEST:]
        return closest.mean(axis=1), closest.std(axis=1)
