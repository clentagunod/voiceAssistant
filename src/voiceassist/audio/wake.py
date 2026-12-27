"""Hears its name while the assistant is asleep, with so little work that it can wait all day.

A very small speech model reads the first seconds of what was said, on one core of the processor.
It is wrong now and then, so its "yes" only means that the large model should listen as well.
"""

from functools import cached_property
from pathlib import Path

import numpy as np

from voiceassist.audio.transcriber import SAMPLE_RATE, ShortWindowWhisper
from voiceassist.core.hearing import Name

_READ_SECONDS = 2.4
_WINDOW_SECONDS = 2.5
_LONGEST_CALL_SECONDS = 7  # longer sentences are no call, so nonstop talk costs next to nothing
_MAX_TOKENS = 16
# Without examples of how it is called, it hears a more common word than a name.
_CALLS = (
    "{0}, next slide. {0}, go back. {0}, stop. {0}, open file number one. Hey {0}, wake up. "
    "{0}, what time is it? {0}, close the window. {0}, play."
)


class NameSpotter:
    def __init__(self, model_folder: Path) -> None:
        self._folder = model_folder

    @cached_property
    def _model(self) -> ShortWindowWhisper:
        """Loaded when it is needed for the first time, which takes a fraction of a second."""
        return ShortWindowWhisper(
            self._folder, _WINDOW_SECONDS, device="cpu", compute_type="int8", cpu_threads=1
        )

    def __call__(self, audio: np.ndarray, name: Name) -> bool:
        """Whether this may begin with the name."""
        if len(audio) > _LONGEST_CALL_SECONDS * SAMPLE_RATE:
            return False
        segments, _ = self._model.transcribe(
            audio[: round(_READ_SECONDS * SAMPLE_RATE)],
            language="en",
            beam_size=1,
            temperature=0.0,
            initial_prompt=_CALLS.format(name.shown),
            condition_on_previous_text=False,
            without_timestamps=True,
            max_new_tokens=_MAX_TOKENS,
        )
        return name.split_off(" ".join(segment.text.strip() for segment in segments))[1]
