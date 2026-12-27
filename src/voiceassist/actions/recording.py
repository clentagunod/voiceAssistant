"""Records the screen, and what the microphone hears, as a video in the Videos folder.

ffmpeg does the work. It gets a longest time and size, so that it can never fill the disk, and it
finishes the video properly even if this app is killed.
"""

import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from voiceassist.actions.errors import ActionError
from voiceassist.actions.machine import known_folder
from voiceassist.core.numbers import say_duration

log = logging.getLogger(__name__)

_PROGRAM = "ffmpeg"
_COUNTDOWN = 3  # seconds, so that its own "Recording starts…" is not in the video
_LONGEST = 3 * 60 * 60
_GIGABYTE = 1_000_000_000
_LEAVE_FREE = 1
_LOOK_SECONDS = 0.5
_ENDING_SECONDS = 15
_IS_ON = "Recording the screen and the microphone. “Stop recording” saves the video."
_FAILED = "I couldn't record the screen."


class ScreenRecorder:
    def __init__(
        self,
        microphone: Callable[[], str],
        notify: Callable[[str], None],
        countdown: float = _COUNTDOWN,
    ) -> None:
        """`microphone` tells which one to record, or "" for the default one. `notify` shows what
        is going on, and hides it with ""."""
        self._microphone = microphone
        self._notify = notify
        self._countdown = countdown
        self._thread: threading.Thread | None = None
        self._must_end = threading.Event()
        self._begun: float | None = None  # None while it still counts down
        self._saved_seconds = 0
        self._news = ""

    def do(self, what: str) -> str:
        return {"start": self.start, "stop": self.stop, "about": self.about}[what]()

    def start(self) -> str:
        if self._is_on:
            raise ActionError("I'm already recording.")
        if not shutil.which(_PROGRAM):
            raise ActionError(f"Recording needs the program {_PROGRAM}.")
        if not os.environ.get("DISPLAY"):
            raise ActionError("I can't see the screen.")
        folder = known_folder("VIDEOS")
        most = shutil.disk_usage(folder).free - _LEAVE_FREE * _GIGABYTE
        if most < _GIGABYTE:
            raise ActionError("There is too little free space for a video.")
        path = folder / f"Recording {datetime.now():%Y-%m-%d %H-%M-%S}.mp4"
        self._must_end.clear()
        self._begun, self._saved_seconds, self._news = None, 0, ""
        self._thread = threading.Thread(
            target=self._record, args=(path, most), name="recording", daemon=True
        )
        self._thread.start()
        return f"Recording starts in {_COUNTDOWN} seconds."

    def stop(self) -> str:
        if not self._is_on:
            raise ActionError("I'm not recording.")
        self._must_end.set()
        self._thread.join(2 * _ENDING_SECONDS)
        self._news = ""  # This reply says it.
        if self._begun is None:
            return "Okay, I won't record."
        if not self._saved_seconds:
            raise ActionError(_FAILED)
        return f"Saved {say_duration(self._saved_seconds)} in your Videos folder."

    def about(self) -> str:
        if not self._is_on:
            return "No, I'm not recording."
        seconds = round(time.monotonic() - self._begun) if self._begun else 0
        return f"Yes, I've been recording for {say_duration(max(1, seconds))}."

    def news(self) -> str:
        """Something to say if it ended by itself."""
        news, self._news = self._news, ""
        return news

    def close(self) -> None:
        """Save the video before the assistant goes away."""
        if self._is_on:
            try:
                self._notify(f"The recording ended too. {self.stop()}")
            except ActionError as error:
                self._notify(str(error))

    @property
    def _is_on(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _record(self, path: Path, most: int) -> None:
        """Runs on its own thread for as long as the video, because ffmpeg ends with it."""
        if self._must_end.wait(self._countdown):
            return
        self._begun = time.monotonic()
        with tempfile.TemporaryFile() as problems:
            try:
                process = subprocess.Popen(  # noqa: S603 - a fixed program, no shell
                    self._command(path, most),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=problems,
                )
            except OSError:
                log.exception("Could not start %s", _PROGRAM)
                self._news = _FAILED
                return
            self._notify(_IS_ON)
            while process.poll() is None and not self._must_end.wait(_LOOK_SECONDS):
                pass
            try:
                process.communicate(b"q", timeout=_ENDING_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            if process.returncode == 0 and path.is_file():
                self._saved_seconds = max(1, round(time.monotonic() - self._begun))
                self._news = (
                    "The recording ended, because it was too long or the disk is almost full. "
                    "It's in your Videos folder."
                )
            else:
                self._news = _FAILED
                problems.seek(0)
                log.error("%s: %s", _PROGRAM, problems.read()[-2000:].decode(errors="replace"))
        self._notify("")

    def _command(self, path: Path, most: int) -> list[str]:
        # Otherwise the video could not be played if the app is killed.
        start = ["setpriv", "--pdeathsig", "INT"] if shutil.which("setpriv") else []
        return [
            *(*start, "nice", "-n", "5", _PROGRAM, "-hide_banner", "-loglevel", "error"),
            # The screen first. The other way round, the sound came a tenth of a second late.
            *("-thread_queue_size", "64", "-f", "x11grab", "-framerate", "15"),
            *("-i", os.environ["DISPLAY"]),
            *("-thread_queue_size", "1024", "-f", "pulse", "-i", self._microphone() or "default"),
            # The video format needs an even width and height.
            *("-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"),
            *("-c:v", "libx264", "-preset", "veryfast", "-crf", "26"),
            *("-c:a", "aac", "-b:a", "96k", "-ac", "1"),
            *("-t", str(_LONGEST), "-fs", str(most), str(path)),
        ]
