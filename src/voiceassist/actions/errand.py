"""Work that takes a while, such as a summary by the AI model. Everything else goes on meanwhile."""

import logging
import threading
from collections.abc import Callable

from voiceassist.actions.errors import ActionError

log = logging.getLogger(__name__)


class Errand:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._news = ""

    def start(self, work: Callable[[], str]) -> None:
        """`work` returns what to say when it is done, or raises an ActionError with that."""
        self._thread = threading.Thread(target=self._do, args=(work,), name="errand", daemon=True)
        self._thread.start()

    @property
    def is_busy(self) -> bool:
        """Until somebody was told how it ended."""
        return self._thread is not None

    def news(self) -> str:
        """How it ended, once. Empty until then."""
        if self._thread is None or self._thread.is_alive():
            return ""
        self._thread = None
        return self._news

    def _do(self, work: Callable[[], str]) -> None:
        try:
            self._news = work()
        except ActionError as error:
            self._news = str(error)
        except Exception:
            log.exception("Work in the background failed")
            self._news = "Something went wrong while I was writing."
