"""What only the assistant itself can do, for the actions that need it. It fills these in."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Abilities:
    # A command as text. Returns the reply.
    carry_out: Callable[[str], str] = lambda _step: ""
    # What the AI model writes about a task, a text, and with how many tokens. "" without a model.
    think: Callable[[str, str, int], str] = lambda _task, _text, _tokens: ""
    will_think: Callable[[], bool] = lambda: False  # whether the AI model is still getting ready
    # Say something and wait until that is over. Raises an ActionError without a voice.
    speak: Callable[[str], None] = lambda _text: None
    hush: Callable[[], None] = lambda: None  # stop speaking at once
    hears_someone: Callable[[], bool] = lambda: False  # whether somebody is speaking right now
    notify: Callable[[str], None] = lambda _text: None  # show something, and hide it with ""
