"""Turns speech into a voiceprint: numbers that describe how someone sounds, not what they say."""

from pathlib import Path

import numpy as np
import onnxruntime

from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.models import ModelError

# The model learned from these exact features (Kaldi's), so they must not be changed.
_WINDOW = 400  # samples, 25 ms
_STEP = 160  # 10 ms
_FFT = 512
_BANDS = 80
_LOWEST_HZ = 20
_PRE_EMPHASIS = 0.97

_SILENCE_DB = 30  # this much quieter than the loudest moment counts as silence
# A quarter of a second is a quick "Ana". Of 25 people, 75% were recognized by that little speech,
# 96% by half a second, and strangers passed for them in less than 1%.
_SHORTEST = SAMPLE_RATE // 4


def trim_silence(audio: np.ndarray) -> np.ndarray:
    """Cut the quiet parts before and after the speech."""
    count = audio.size // _STEP
    if not count:
        return audio[:0]
    power = np.mean(np.square(audio[: count * _STEP].reshape(count, _STEP)), axis=1)
    decibels = 10 * np.log10(power + 1e-10)
    loud = np.flatnonzero(decibels > max(decibels.max() - _SILENCE_DB, -60))
    if not loud.size:
        return audio[:0]
    return audio[loud[0] * _STEP : (loud[-1] + 1) * _STEP]


class VoicePrinter:
    """Loads its model on first use, because most people never turn voice recognition on."""

    def __init__(self, model_file: Path) -> None:
        self._model_file = model_file
        self._session: onnxruntime.InferenceSession | None = None

    def __call__(self, audio: np.ndarray) -> np.ndarray | None:
        """Return a unit-length voiceprint, or None if there is too little speech."""
        speech = trim_silence(audio)
        if speech.size < _SHORTEST:
            return None
        session = self._session or self._load()
        vector = np.ravel(session.run(None, {"feats": _features(speech)[None]})[0])
        return vector / np.linalg.norm(vector)

    def _load(self) -> onnxruntime.InferenceSession:
        if not self._model_file.is_file():
            raise ModelError(
                "Voice recognition is not downloaded yet. Run: voiceassist setup recognition"
            )
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 4
        self._session = onnxruntime.InferenceSession(
            str(self._model_file), options, providers=["CPUExecutionProvider"]
        )
        return self._session


def _features(audio: np.ndarray) -> np.ndarray:
    """Loudness in 80 pitch bands every 10 ms, with the average of each band removed."""
    samples = audio.astype(np.float64) * 32_768
    frames = np.lib.stride_tricks.sliding_window_view(samples, _WINDOW)[::_STEP]
    frames = frames - frames.mean(axis=1, keepdims=True)
    before = np.concatenate([frames[:, :1], frames[:, :-1]], axis=1)
    spectrum = np.fft.rfft((frames - _PRE_EMPHASIS * before) * _HAMMING, _FFT)
    bands = np.square(np.abs(spectrum)) @ _BAND_FILTERS.T
    logs = np.log(np.maximum(bands, np.finfo(np.float32).eps))
    return (logs - logs.mean(axis=0)).astype(np.float32)


def _mel(hertz: np.ndarray | float) -> np.ndarray:
    """The mel scale spaces pitches the way people hear them."""
    return 1127 * np.log(1 + np.asarray(hertz, dtype=np.float64) / 700)


def _make_band_filters() -> np.ndarray:
    lowest, highest = _mel(_LOWEST_HZ), _mel(SAMPLE_RATE / 2)
    width = (highest - lowest) / (_BANDS + 1)
    start = lowest + np.arange(_BANDS)[:, None] * width
    pitch = _mel(np.arange(_FFT // 2) * SAMPLE_RATE / _FFT)
    rising, falling = (pitch - start) / width, (start + 2 * width - pitch) / width
    return np.pad(np.maximum(0, np.minimum(rising, falling)), ((0, 0), (0, 1)))


_BAND_FILTERS = _make_band_filters()
_HAMMING = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(_WINDOW) / (_WINDOW - 1))
