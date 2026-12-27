"""Every preference, its default and its limits.

The CLI and the Settings page are both generated from SETTINGS, so adding an entry
here is all it takes to make a new preference editable.
"""

from dataclasses import dataclass
from typing import Any


class SettingError(ValueError):
    """The setting name or value is not valid."""


@dataclass(frozen=True)
class Setting:
    key: str
    default: Any
    group: str
    label: str
    help: str = ""
    choices: tuple[str, ...] = ()
    names: tuple[str, ...] = ()  # what the window shows for each choice, if not the value itself
    minimum: float | None = None
    maximum: float | None = None
    needs_restart: bool = False
    hidden: bool = False

    def parse(self, value: Any) -> Any:
        """Convert a raw value to this setting's type, or raise SettingError."""
        kind = type(self.default)
        try:
            if kind is bool:
                parsed = self._parse_bool(value)
            elif kind is str:
                parsed = str(value).strip()
            else:
                parsed = kind(value)
        except (TypeError, ValueError):
            raise SettingError(f"{self.key} must be a {_KIND_NAMES[kind]}, not {value!r}") from None
        if self.choices and parsed not in self.choices:
            raise SettingError(f"{self.key} must be one of: {', '.join(self.choices)}")
        # Written as "not >=" so that NaN is rejected as well.
        if self.minimum is not None and not parsed >= self.minimum:
            raise SettingError(f"{self.key} must be at least {self.minimum}")
        if self.maximum is not None and not parsed <= self.maximum:
            raise SettingError(f"{self.key} must be at most {self.maximum}")
        if self.key == "assistant.name" and not parsed:
            raise SettingError("assistant.name cannot be empty")
        return parsed

    @staticmethod
    def _parse_bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        raise ValueError(value)


_KIND_NAMES = {bool: "yes/no value", int: "whole number", float: "number", str: "text"}

SETTINGS: tuple[Setting, ...] = (
    Setting(
        "recognition.mode",
        "general",
        "Voice recognition",
        "Who can give commands",
        "General: anyone, by the rules under “Listen for commands”. Voice Recognition: only the "
        "saved voices below. They don't need to say the name, and other people are ignored.",
        choices=("general", "voice"),
        names=("General", "Voice Recognition"),
    ),
    Setting(
        "recognition.strictness",
        "balanced",
        "Voice recognition",
        "How sure it must be",
        "Strict: fewer mix-ups, but you may have to repeat yourself. Relaxed: the opposite.",
        choices=("relaxed", "balanced", "strict"),
        names=("Relaxed", "Balanced", "Strict"),
    ),
    Setting("assistant.name", "Ana", "Assistant", "Name", "Say this before a command."),
    Setting(
        "assistant.aliases",
        "Anna, Hannah, Ann, Onna",
        "Assistant",
        "Also answers to",
        "Other spellings of the name that speech recognition may write. Separate with commas.",
    ),
    Setting(
        "assistant.mode",
        "name",
        "Assistant",
        "Listen for commands",
        "name: only after its name. button: only after you press Talk. "
        "always: any sentence that clearly matches (may trigger by accident).",
        choices=("name", "button", "always"),
    ),
    Setting(
        "assistant.reply_seconds",
        8.0,
        "Assistant",
        "Wait for an answer (seconds)",
        "How long it waits after “Yes?”, a question, or the Talk button.",
        minimum=2,
        maximum=30,
    ),
    Setting(
        "standby.enabled",
        True,
        "Assistant",
        "Wake up when I call",
        "After “stop listening” or a click on the circle it sleeps, and its name wakes it. The "
        "microphone stays on for that, but it takes almost no power. If this is off, it really "
        "stops.",
    ),
    Setting(
        "matcher.run_score",
        0.72,
        "Matching",
        "Run at or above",
        "A command this similar runs immediately.",
        minimum=0.5,
        maximum=1,
    ),
    Setting(
        "matcher.ask_score",
        0.60,
        "Matching",
        "Ask at or above",
        "Between this and the value above, it asks “Did you mean…?” first.",
        minimum=0.3,
        maximum=1,
    ),
    Setting(
        "language.enabled",
        False,
        "Free wording",
        "Understand my own words",
        "Say the name, then ask in any words, such as “could you make this writing heavier”. If no "
        "phrase fits, an AI model on this computer looks for the action you mean. It can only do "
        "what is on the Actions page.",
        needs_restart=True,
    ),
    Setting(
        "clicking.enabled",
        False,
        "Clicking",
        "Click by voice",
        "Say “show numbers”, then “click 4”, or “click Sign in”. For this, I use the desktop's "
        "accessibility service, which tells me what is on the screen. Close and reopen programs "
        "that are already open, so that they notice it.",
    ),
    Setting("clicking.turned_on", False, "Clicking", "Service turned on by this app", hidden=True),
    Setting("voice.enabled", True, "Voice", "Speak replies"),
    Setting("voice.speed", 1.0, "Voice", "Speed", minimum=0.5, maximum=2),
    Setting("voice.volume", 1.0, "Voice", "Volume", minimum=0, maximum=1),
    Setting(
        "voice.model",
        "en_US-hfc_female-medium",
        "Voice",
        "Voice file",
        "Name of a Piper voice in data/models/piper, without .onnx.",
        needs_restart=True,
    ),
    Setting(
        "audio.microphone",
        "",
        "Microphone",
        "Microphone",
        "A Bluetooth headset must be paired in the system's Bluetooth settings first. While its "
        "microphone is on, its sound is only as good as a phone call. Music returns afterwards.",
        needs_restart=True,
    ),
    Setting(
        "audio.connect_headset",
        True,
        "Microphone",
        "Connect the headset for me",
        "If a Bluetooth headset is chosen but not connected when you start listening.",
        needs_restart=True,
    ),
    Setting(
        "audio.if_away",
        "default",
        "Microphone",
        "If that microphone is gone",
        "For example, when the headset's battery is empty. It is used again when it returns.",
        choices=("default", "stop"),
        names=("Continue with the default microphone", "Stop listening"),
        needs_restart=True,
    ),
    Setting(
        "audio.pause_ms",
        600,
        "Microphone",
        "Pause that ends a command (ms)",
        "Lower is faster, but may cut you off mid-sentence.",
        minimum=250,
        maximum=2000,
        needs_restart=True,
    ),
    Setting(
        "whisper.threads",
        6,
        "Microphone",
        "CPU threads for speech recognition",
        minimum=1,
        maximum=32,
        needs_restart=True,
    ),
    Setting(
        "compute.device",
        "software",
        "GPU acceleration",
        "Understand speech with",
        "Hardware answers about 5 times faster, but uses more battery. If the graphics card "
        "can't be used, it continues with Software and tells you. This also counts for the AI "
        "model of “Free wording”.",
        choices=("software", "hardware"),
        names=("Software (processor)", "Hardware (NVIDIA graphics card)"),
        needs_restart=True,
    ),
    Setting(
        "window.live_words",
        True,
        "Window",
        "Show words while I speak",
        "Shows everything it hears on the Home page, not only commands. Nothing extra is saved. "
        "Turn it off to use less power.",
    ),
    Setting(
        "window.stay",
        False,
        "Window",
        "Keep running when I close it",
        "It stays next to the clock, where a click opens it again. “Quit” in its menu ends it.",
    ),
    Setting(
        "window.autostart",
        False,
        "Window",
        "Start with the computer",
        "It starts quietly when you log in, stays next to the clock and waits for its name.",
    ),
    Setting("window.circle", "", "Window", "Position of the small circle", hidden=True),
    Setting("window.hide_files", False, "Window", "Hide the names of the files", hidden=True),
    Setting("class.current", 0, "Class", "Number of the class in use", hidden=True),
    # Only read to bring over what an older version saved; see storage/upgrade.py.
    Setting("lesson.active", "photosynthesis", "Lesson", "Active lesson", hidden=True),
)

_BY_KEY = {setting.key: setting for setting in SETTINGS}


def get_setting(key: str) -> Setting:
    try:
        return _BY_KEY[key]
    except KeyError:
        raise SettingError(f"Unknown setting: {key}") from None


def check_scores(run_score: float, ask_score: float) -> None:
    """The two matching limits only make sense in this order."""
    if ask_score > run_score:
        raise SettingError("“Ask at or above” cannot be higher than “Run at or above”")
