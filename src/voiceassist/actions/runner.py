"""Carries out the actions listed in the catalog."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from voiceassist.actions.abilities import Abilities
from voiceassist.actions.apps import (
    OWN_APPS,
    App,
    OwnApp,
    as_app,
    installed_apps,
    open_app,
    own_number,
)
from voiceassist.actions.captions import Captions
from voiceassist.actions.catalog import ACTIONS, TargetKind
from voiceassist.actions.computer import Computer
from voiceassist.actions.desktop import Desktop
from voiceassist.actions.display import Show
from voiceassist.actions.errors import ActionError
from voiceassist.actions.impress import ImpressController
from voiceassist.actions.modes import Mode
from voiceassist.actions.office import office_commands
from voiceassist.actions.sound import change_volume, mute, set_volume
from voiceassist.actions.timetable import Lesson
from voiceassist.core.commands import Command
from voiceassist.core.numbers import Value, find_duration, find_number
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf

_VOLUME_STEP = 10


class ActionRunner:
    def __init__(
        self,
        database: Database,
        impress: ImpressController | None = None,
        may_open: Callable[[str], bool] = lambda _app: False,
        desktop: Desktop | None = None,
        show: Show = lambda _: None,
    ) -> None:
        """`show` gets what should be seen, such as numbers over everything that can be clicked."""
        self._database = database
        self._impress = impress or ImpressController()
        self._may_open = may_open
        self.abilities = Abilities()
        self._computer = Computer(
            database,
            desktop or Desktop(),
            self._impress.open,
            self._impress.new,
            self._impress.text,
            self._impress,
            show,
            self.abilities,
        )
        self._handlers: dict[str, Callable[[Any], str | None]] = {
            "file.open": self._computer.files.open,
            "presentation.next": lambda _: self._impress.next(),
            "presentation.previous": lambda _: self._impress.previous(),
            "presentation.first": lambda _: self._impress.first(),
            "presentation.last": lambda _: self._impress.last(),
            "presentation.goto": self._go_to_slide,
            "presentation.skip": lambda count: f"Slide {self._impress.skip(count)}.",
            "presentation.back": lambda count: f"Slide {self._impress.skip(-count)}.",
            "presentation.blank": lambda _: self._impress.blank(),
            "presentation.resume": lambda _: self._impress.resume(),
            "presentation.close": lambda _: self._impress.end(),
            "app.open": self._open_app,
            "timer.start": lambda seconds: self._computer.timer.start(seconds),
            "timer.left": lambda _: self._computer.timer.tell(),
            "timer.cancel": lambda _: self._computer.timer.cancel(),
            "clock.time": lambda _: f"It is {datetime.now():%-I:%M %p}.",
            "clock.date": lambda _: f"Today is {datetime.now():%A, %B %-d, %Y}.",
            "sound.up": lambda _: f"Volume {change_volume(_VOLUME_STEP)} percent.",
            "sound.down": lambda _: f"Volume {change_volume(-_VOLUME_STEP)} percent.",
            "sound.set": lambda percent: f"Volume {set_volume(percent)} percent.",
            "sound.mute": lambda _: mute(True),
            "sound.unmute": lambda _: mute(False),
            "assistant.say": lambda _: None,
            "assistant.stop": lambda _: None,
            "assistant.wake": lambda _: "I'm listening.",
            "assistant.off": lambda _: "Goodbye.",
        }

    def run(self, command: Command, value: Value | None = None) -> str:
        """Carry out a command. Returns what to say if the command has no reply of its own.

        `value` is the number, the seconds or the text that was said, for phrases that have one.
        """
        tidier = self._computer.tidier
        if tidier.was_just_done and (command.action, command.target) == ("office.run", "Undo"):
            return tidier.put_back()
        tidier.was_just_done = False
        if command.action == "office.run":
            office = office_commands()[command.target]
            if not (office.keys and self._computer.press_elsewhere(office.keys)):
                self._impress.do(office, value)
            return ""
        if command.action == "computer.run":
            return self._computer.run(command.target, value)
        return self._handlers[command.action](_target(command, value)) or ""

    @property
    def mode(self) -> Mode | None:
        """What it does with everything it hears, if anything."""
        return self._computer.mode

    def end_mode(self) -> str:
        return self._computer.end_mode()

    @property
    def captions(self) -> Captions:
        return self._computer.captions

    def reload(self) -> None:
        """Use the user's lists as they are now."""
        self._computer.reminders.reload()

    def close(self) -> None:
        """Let go of everything that runs in the background."""
        self._computer.end_mode()
        self._computer.recorder.close()

    @property
    def is_timer_running(self) -> bool:
        return self._computer.timer.is_running

    @property
    def is_ringing(self) -> bool:
        """Whether an alarm goes on until somebody stops it."""
        return self._computer.reminders.is_ringing

    def stop_ringing(self) -> None:
        self._computer.reminders.stop_ringing()

    def reminder(self) -> str:
        """Something to say without being asked, such as that the time is up."""
        computer = self._computer
        return (
            computer.timer.news()
            or computer.reminders.due()
            or computer.lesson.errand.news()
            or computer.quizzes.errand.news()
            or computer.recorder.news()
        )

    def lesson(self) -> Lesson | None:
        """One that begins now and has a routine to offer."""
        return self._computer.timetable.due()

    def warning(self) -> str:
        """The same, but nobody has to know it later: that the time is almost up."""
        return self._computer.timer.warning()

    @property
    def is_writing(self) -> bool:
        """Whether the AI model is still needed, although nobody is waiting for it."""
        return self._computer.lesson.errand.is_busy or self._computer.quizzes.errand.is_busy

    @property
    def is_busy(self) -> bool:
        """Whether something is going on that would end together with the assistant."""
        computer = self._computer
        return (
            computer.mode is not None
            or computer.captions.is_on
            or computer.recorder.is_on
            or self.is_timer_running
            or self.is_ringing
            or self.is_writing
        )

    def _go_to_slide(self, number: int) -> str:
        self._impress.go_to(number)
        return f"Slide {number}."

    def _open_app(self, target: str) -> str:
        app = self._find_app(target)
        if app is None:
            raise ActionError("That app isn't installed on this computer.")
        if not self._may_open(target):
            raise ActionError(f"I may not open {app.name} yet. Allow it on the Apps page.")
        try:
            open_app(app)
        except OSError:
            raise ActionError(f"I couldn't open {app.name}.") from None
        return f"Opening {app.name}."

    def _find_app(self, target: str) -> App | None:
        installed = installed_apps()
        if (number := own_number(target)) is None:
            return installed.get(target)
        own = Shelf(self._database, OWN_APPS, OwnApp).get(number)
        return as_app(number, own, installed) if own else None


def _target(command: Command, value: Value | None) -> Value:
    """What the action works with: an app or a number."""
    kind = ACTIONS[command.action].target
    if kind in (TargetKind.NUMBER, TargetKind.DURATION):
        find = find_number if kind is TargetKind.NUMBER else find_duration
        fixed = find(command.target)
        return fixed.value if fixed else value or 0
    return command.target
