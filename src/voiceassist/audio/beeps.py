"""Short sounds that can take the place of a spoken answer."""

from enum import Enum

import numpy as np

_LOUDNESS = 0.35
_ATTACK = 0.005  # seconds. Without it, a tone begins with a click.


class Beep(Enum):
    """What it means, as tones: how high each one is in hertz, and how long in seconds."""

    DONE = ((880, 0.14),)
    ASKING = ((660, 0.10), (990, 0.14))  # It goes up, like the voice of somebody who asks.
    FAILED = ((330, 0.12), (220, 0.18))


def sound_of(beep: Beep, rate: int) -> np.ndarray:
    return np.concatenate([_tone(*tone, rate) for tone in beep.value])


def _tone(hertz: float, seconds: float, rate: int) -> np.ndarray:
    """It fades away like a small bell."""
    at = np.arange(round(seconds * rate)) / rate
    fade = np.minimum(at / _ATTACK, 1) * (1 - at / seconds) ** 2
    return (_LOUDNESS * fade * np.sin(2 * np.pi * hertz * at)).astype(np.float32)
