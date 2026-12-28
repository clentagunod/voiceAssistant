"""The only things a command is allowed to do."""

from dataclasses import dataclass
from enum import Enum


class TargetKind(Enum):
    NONE = "none"
    NUMBER = "number"  # said in the phrase ("slide {number}") or fixed in the target ("5")
    DURATION = "duration"  # the same for lengths of time ("5 minutes")
    APP = "app"
    OFFICE = "office"
    COMPUTER = "computer"


@dataclass(frozen=True)
class ActionInfo:
    label: str
    target: TargetKind = TargetKind.NONE
    tells: bool = False  # The reply tells something that can't be seen; see also listed.py.


ACTIONS: dict[str, ActionInfo] = {
    "file.open": ActionInfo("Open a file by its number", TargetKind.NUMBER),
    "presentation.next": ActionInfo("Go to the next slide"),
    "presentation.previous": ActionInfo("Go to the previous slide"),
    "presentation.first": ActionInfo("Go to the first slide"),
    "presentation.last": ActionInfo("Go to the last slide"),
    "presentation.goto": ActionInfo("Go to a slide by its number", TargetKind.NUMBER),
    "presentation.skip": ActionInfo("Skip some slides", TargetKind.NUMBER),
    "presentation.back": ActionInfo("Go back some slides", TargetKind.NUMBER),
    "presentation.blank": ActionInfo("Make the screen black"),
    "presentation.resume": ActionInfo("Show the slide again after a black screen"),
    "presentation.close": ActionInfo("End the slideshow"),
    "app.open": ActionInfo("Open an app", TargetKind.APP),
    "computer.run": ActionInfo("Do something on this computer", TargetKind.COMPUTER),
    "office.run": ActionInfo("Do something in LibreOffice", TargetKind.OFFICE),
    "timer.start": ActionInfo("Start a timer", TargetKind.DURATION, tells=True),
    "timer.left": ActionInfo("Say how much time is left", tells=True),
    "timer.cancel": ActionInfo("Stop the timer"),
    "clock.time": ActionInfo("Say what time it is", tells=True),
    "clock.date": ActionInfo("Say what day it is", tells=True),
    "sound.up": ActionInfo("Make the sound louder"),
    "sound.down": ActionInfo("Make the sound softer"),
    "sound.set": ActionInfo("Set the volume", TargetKind.NUMBER),
    "sound.mute": ActionInfo("Turn the sound off"),
    "sound.unmute": ActionInfo("Turn the sound back on"),
    "assistant.say": ActionInfo("Only say the reply", tells=True),
    "assistant.stop": ActionInfo("Stop listening until I call you"),
    "assistant.wake": ActionInfo("Listen again"),
    "assistant.off": ActionInfo("Turn the assistant off completely"),
}
