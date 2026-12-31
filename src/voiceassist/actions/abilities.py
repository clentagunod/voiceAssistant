"""What only the assistant itself can do, for the actions that need it. It fills these in."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Abilities:
    # A command as text. Returns the reply. With True after it, the history gets it as well.
    carry_out: Callable[..., str] = lambda _step, _remember=False: ""
    # What the AI model writes about a task, a text, and with how many tokens. "" without a model.
    # A grammar and a patience may follow; see LanguageModel.write. Raises an ActionError if the
    # model is busy for longer than that.
    think: Callable[..., str] = lambda *_: ""
    will_think: Callable[[], bool] = lambda: False  # whether the AI model is still getting ready
    can_think: Callable[[], bool] = lambda: False  # whether it is on and ready
    # Say something and wait until that is over. Raises an ActionError without a voice or speaker,
    # also for "".
    speak: Callable[[str], None] = lambda _text: None
    hush: Callable[[], None] = lambda: None  # stop speaking at once
    hears_someone: Callable[[], bool] = lambda: False  # whether somebody is speaking right now
    notify: Callable[[str], None] = lambda _text: None  # show something, and hide it with ""
    # After settings were changed. True if some of them only count when it starts again.
    use_settings: Callable[[bool], None] = lambda _starts_again: None
    # When Qwen replies are on, questions can use their model even without free wording.
    answer: Callable[[str, str, int], str] | None = None
