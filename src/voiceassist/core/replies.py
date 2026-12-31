"""Choose one saved line, or let the local model speak after an action succeeded."""

import logging
import re
import secrets
from typing import Any

from voiceassist.actions.answers import context_for, for_level
from voiceassist.core.commands import Command
from voiceassist.core.language import LanguageModel, what_it_does
from voiceassist.core.numbers import DURATION, Value, fill_in
from voiceassist.core.text import are_opposites, is_negated, normalize

log = logging.getLogger(__name__)

# Only these computer actions have simple acknowledgements safe to paraphrase. In
# particular, no dictation, student records, window titles, notes or routine output.
_SIMPLE = {
    "app",
    "window",
    "quit",
    "switch",
    "workspace",
    "light",
    "energy",
    "quiet",
    "folder",
    "site",
    "settings",
    "bluetooth",
    "wifi",
    "scroll",
    "web",
    "media",
}
# The small model needs examples to confirm a completed action instead of offering to do it.
_CONFIRMATIONS = (
    ("Open Firefox", "Firefox is ready."),
    ("Go to slide 3", "Here's slide 3."),
    ("Close Settings", "I've closed Settings."),
    ("Switch to the next tab", "Here's the next tab."),
    ("Mute the sound", "Sound muted."),
)
_NUMBERS = re.compile(r"\d+(?:\.\d+)?")


class Replies:
    def __init__(self, settings: dict[str, Any], model: LanguageModel | None) -> None:
        self._last: dict[tuple[str, ...], str] = {}
        self._name = settings["assistant.name"]
        self._model = model if settings["replies.enabled"] else None
        self._temperature = settings["replies.temperature"]
        self._detailed = settings["answers.length"] == "detailed"
        self._persona = (
            f"You are {self._name}, an offline voice assistant. {settings['replies.instructions']}"
        )
        self._context = context_for(settings.get)
        self._wishes = f"{for_level(settings.get)} {settings['answers.instructions']}"

    def _saved(self, command: Command, value: Value | None) -> str:
        template = command.reply
        if command.alternatives:
            key = what_it_does(command)
            previous = self._last.get(key)
            choices = [line for line in command.replies if line != previous]
            template = self._last[key] = secrets.choice(choices or command.replies)
        if isinstance(value, str) and DURATION in template:
            value = None
        return fill_in(template.replace("{name}", self._name), value)

    def after(
        self,
        command: Command,
        value: Value | None,
        request: str,
        result: str,
        *,
        exact: bool = False,
    ) -> str:
        """Use a generated reply once, or the usual fallback. Never run the action again."""
        if self._model:
            if exact and result:
                return result
            if not exact and (reply := self._generate(command, request, result)):
                return reply
        return self._saved(command, value) or result

    def _generate(self, command: Command, request: str, result: str) -> str:
        if command.action == "assistant.say" or command.target.startswith("greet "):
            length = "two or three sentences" if self._detailed else "one short sentence"
            role = self._context or "You help the teacher with lessons, slides, apps and timers. "
            task = f"{role}{self._wishes} Speak as {self._name} in {length} of plain English."
            reply = self.write(task, request[:300], 80 if self._detailed else 40)
            if command.target == "greet name" and self._name.casefold() not in reply.casefold():
                return result
            return reply
        if command.action == "computer.run" and command.target.partition(" ")[0] not in _SIMPLE:
            return ""
        fact = result or request
        task = (
            f"{self._context}"
            "Briefly confirm the completed computer command. Speak in first person. "
            f"Output only the confirmation. {self._wishes}"
        )
        reply = self.write(task, fact[:300], 30, confirming=True)
        # Small models sometimes change a number or even reverse an action.
        if (
            _NUMBERS.findall(reply) != _NUMBERS.findall(fact)
            or "?" in reply
            or is_negated(reply)
            or are_opposites(normalize(fact), normalize(reply))
        ):
            return ""
        return reply

    def write(self, task: str, text: str, tokens: int, *, confirming: bool = False) -> str:
        """Skip the queue if the model is busy. Its words can only be spoken or displayed."""
        if not self._model or not self._model.is_ready:
            return ""
        try:
            written = self._model.write(
                f"{self._persona}\n{task}",
                text,
                tokens,
                patience=0,
                temperature=self._temperature,
                seconds=8,
                examples=_CONFIRMATIONS if confirming else (),
            )
            return " ".join((written or "").split())
        except TimeoutError:
            return ""
        except Exception:
            # The action has already succeeded. Don't log any of the request or response.
            log.warning("Could not generate a reply. Using the usual reply.")
            return ""
