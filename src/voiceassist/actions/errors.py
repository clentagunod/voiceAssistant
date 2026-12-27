"""What an action raises when it was not carried out."""

from collections.abc import Callable


class ActionError(RuntimeError):
    """An action could not be done. The message is spoken to the user."""


class NeedsYes(ActionError):
    """This should not happen by accident. The message is a question, and `go_on` does it."""

    def __init__(self, question: str, go_on: Callable[[], str]) -> None:
        super().__init__(question)
        self.go_on = go_on
