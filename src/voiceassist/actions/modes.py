"""What the assistant can do with everything it hears, until it is told to stop."""

from voiceassist.actions.errors import ActionError


class Mode:
    explanation = ""  # for the window, such as "Typing what you say."
    # The method of the transcriber that suits it best. Without one, commands keep working as
    # usual, and only the rest is for this mode.
    way_to_listen = ""
    is_private = False  # Never show or save what was said.
    speaks = False  # Its answers are said aloud, and never shown or saved either.
    reads_aloud = False  # It hears its own voice, so "stop" is all that can be said to it.
    being_read = ""  # what it reads aloud. Nobody has to say this as well.
    patience = 180.0  # It ends by itself after so many seconds without a word.

    @property
    def is_over(self) -> bool:
        """Whether it has nothing left to do."""
        return False

    def take(self, text: str) -> str:
        """Do it with one more sentence. Returns what to show about it, if anything."""
        return ""

    def do(self, what: str) -> str:
        """undo, newline, paragraph or say. Returns what to say about it."""
        raise ActionError("That doesn't work right now.")

    def end(self) -> str:
        """Finish. Returns what to say about it."""
        return ""
