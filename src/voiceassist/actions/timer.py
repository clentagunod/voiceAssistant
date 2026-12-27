"""One countdown. It only runs while the assistant is listening."""

import math
import time
from collections.abc import Callable


class Timer:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._ends: float | None = None

    def start(self, seconds: int) -> None:
        """A new countdown replaces the one before."""
        self._ends = self._clock() + seconds

    def cancel(self) -> None:
        self._ends = None

    @property
    def left(self) -> int | None:
        """Seconds to go, or None if no timer is running."""
        return None if self._ends is None else max(0, math.ceil(self._ends - self._clock()))

    def is_up(self) -> bool:
        """True once, when the time is over."""
        if self._ends is None or self._clock() < self._ends:
            return False
        self._ends = None
        return True
