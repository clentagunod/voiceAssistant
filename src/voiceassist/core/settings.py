"""Every preference, its default and its limits.

The CLI and the Settings page are both generated from SETTINGS, so adding an entry
here is all it takes to make a new preference editable.
"""

from dataclasses import dataclass
from typing import Any

from voiceassist.model_list import LANGUAGE, SPEECH, models_for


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
    longest: int | None = None  # letters
    needs_restart: bool = False
    hidden: bool = False
    is_state: bool = False  # What the app remembers by itself. No profile or backup has it.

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
        if self.longest is not None and len(parsed) > self.longest:
            raise SettingError(f"{self.key} must have at most {self.longest} letters")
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


def _state(key: str, default: Any, group: str, label: str) -> Setting:
    return Setting(key, default, group, label, hidden=True, is_state=True)


_KIND_NAMES = {bool: "yes/no value", int: "whole number", float: "number", str: "text"}
_GRADES = range(1, 13)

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
        "language.model",
        "Qwen3.5-2B",
        "Free wording",
        "AI model",
        choices=tuple(model.key for model in models_for(LANGUAGE)),
        needs_restart=True,
        hidden=True,  # chosen on the Models page, like the next two
    ),
    Setting(
        "replies.enabled",
        False,
        "Qwen replies",
        "Let Qwen write replies",
        "Write a fresh reply on this computer instead of using your saved lines. Works even "
        "with Free wording off. While Qwen is busy or unavailable, the usual replies still work.",
        needs_restart=True,
    ),
    Setting(
        "replies.model",
        "Qwen3.5-0.8B",
        "Qwen replies",
        "Reply model",
        "The smallest model uses the least memory. Choosing the same model as Free wording "
        "lets both features share one copy.",
        choices=tuple(model.key for model in models_for(LANGUAGE)),
        names=tuple(model.name for model in models_for(LANGUAGE)),
        needs_restart=True,
    ),
    Setting(
        "replies.instructions",
        "",
        "Qwen replies",
        "Personality and tone",
        "For example, “Be warm and call me Coach.” Also uses the assistant’s name and your "
        "preferences under AI answers. Keep private information out of these instructions.",
        longest=300,
    ),
    Setting(
        "replies.temperature",
        0.65,
        "Qwen replies",
        "Variation",
        "Choose 0 for consistent wording or up to 1 for more variety.",
        minimum=0,
        maximum=1,
    ),
    Setting(
        "answers.context",
        "",
        "AI answers",
        "Context for Qwen",
        "Tell Qwen what role to play, how to speak and what to keep in mind for answers, "
        "greetings and confirmations. Leave out private details.",
        longest=2000,
    ),
    Setting(
        "answers.length",
        "short",
        "AI answers",
        "Length of an answer",
        "For questions like “why is the sky blue”, with Free wording or Qwen replies on. "
        "The longer the answer, the more mistakes it makes. “Stop” ends it in a pause.",
        choices=("short", "detailed"),
        names=("Short: one or two sentences", "Detailed: four to six sentences"),
    ),
    Setting(
        "answers.level",
        "anyone",
        "AI answers",
        "Explain it for",
        "Answers and quizzes then use words that fit this grade.",
        choices=("anyone", *(f"grade {number}" for number in _GRADES)),
        names=("Anyone", *(f"Grade {number}" for number in _GRADES)),
    ),
    Setting(
        "answers.instructions",
        "",
        "AI answers",
        "Your wishes for every answer",
        "In your own words, such as “end with a question for my class”. Ask for English only: its "
        "Filipino is mostly wrong, and the voice can't read it. Leave this empty for no wishes.",
        longest=300,
    ),
    Setting(
        "learning.enabled",
        True,
        "Learning",
        "Learn from what I do",
        "After two times “yes” to the same question, it stops asking. If you do the same steps on "
        "3 days, it suggests a routine. Everything stays on this computer. You can see and remove "
        "it on the Organizer page, under Learned.",
    ),
    _state("learning.since", "", "Learning", "Look at the history after"),
    _state("learning.told", "", "Learning", "Suggestion that was mentioned"),
    Setting(
        "clicking.enabled",
        False,
        "Clicking",
        "Click by voice",
        "Say “show numbers”, then “click 4”, or “click Sign in”. For this, I use the desktop's "
        "accessibility service, which tells me what is on the screen. Close and reopen programs "
        "that are already open, so that they notice it.",
    ),
    _state("clicking.turned_on", False, "Clicking", "Service turned on by this app"),
    Setting(
        "voice.enabled", True, "Voice", "Speak replies", "Other voices are on the Models page."
    ),
    Setting(
        "voice.beeps",
        False,
        "Voice",
        "Beep instead of speaking",
        "A short beep when something worked, and a low one when I didn't understand you. With "
        "“Speak replies” on, I still speak when a beep can't say it: an answer, a question, or "
        "what went wrong.",
    ),
    Setting(
        "audio.speaker",
        "",
        "Voice",
        "Speaker for my voice",
        "For example your headset, so that the class doesn't hear me. While it isn't connected, my "
        "replies are only shown. Timers, alarms and reminders then use the default speaker.",
    ),
    Setting("voice.speed", 1.0, "Voice", "Speed", minimum=0.5, maximum=2),
    Setting("voice.volume", 1.0, "Voice", "Volume", minimum=0, maximum=1),
    Setting(
        "voice.model",
        "en_US-hfc_female-medium",
        "Voice",
        "Voice file",
        "Name of a Piper voice in data/models/piper, without .onnx.",
        needs_restart=True,
        hidden=True,
    ),
    Setting(
        "speech.language",
        "english",
        "Microphone",
        "What I speak",
        "For dictation, lesson notes, captions and the phrases on your Commands page. The built-in "
        "commands stay English. Filipino needs the model Large Turbo from the Models page.",
        choices=("english", "filipino", "both"),
        names=("English", "Filipino", "English and Filipino"),
        needs_restart=True,
    ),
    Setting(
        "whisper.model",
        "whisper-small.en",
        "Microphone",
        "Model that understands speech",
        choices=tuple(model.key for model in models_for(SPEECH)),
        needs_restart=True,
        hidden=True,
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
        "audio.quiet_limit",
        0,
        "Microphone",
        "Ignore what is softer than (percent)",
        "So that people who talk in the background don't disturb. Press Test above, see how loud "
        "they are, and choose a number that is a little higher. You must be louder than that. 0 "
        "listens to everyone.",
        minimum=0,
        maximum=90,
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
        "window.talk_bar",
        False,
        "Window",
        "Show Talk and the command field",
        "At the bottom of Home: a button to give one command without the name (Ctrl+Space), and a "
        "field to type commands. Talk always shows if “Listen for commands” is set to button.",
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
    _state("window.circle", "", "Window", "Position of the small circle"),
    Setting("window.hide_files", False, "Window", "Hide the names of the files", hidden=True),
    _state("class.current", 0, "Class", "Number of the class in use"),
    _state("class.chosen_at", "", "Class", "When it was chosen"),
    Setting(
        "timer.warning",
        1,
        "Class",
        "Warn before the timer ends (minutes)",
        "It then says how much time is left. 0 turns this off. A timer that is shorter than twice "
        "this time gets no warning.",
        minimum=0,
        maximum=30,
    ),
    Setting(
        "noise.limit",
        60,
        "Class",
        "Too loud from (percent)",
        "Where the noise meter turns red. Try it once in your class, because every room and "
        "microphone is different. “Noise limit 70” changes it as well.",
        minimum=10,
        maximum=100,
    ),
    Setting(
        "window.projector",
        "second",
        "Class",
        "Show large things on",
        "The timer, the score, the noise meter and captions. Without a second screen, they are "
        "always on the main one.",
        choices=("second", "main"),
        names=("The second screen, such as a projector", "The main screen"),
    ),
    # Only read to bring over what an older version saved; see storage/upgrade.py.
    _state("lesson.active", "photosynthesis", "Lesson", "Active lesson"),
)

PREFERENCES = tuple(setting for setting in SETTINGS if not setting.is_state)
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
