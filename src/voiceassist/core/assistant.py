"""The assistant: hears a sentence, decides, acts, replies.

Everything that touches the microphone, Whisper or LibreOffice runs on the one thread that
calls run(). Other threads (the GUI) only post requests, so no two actions ever overlap.
"""

import contextlib
import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Protocol

import numpy as np

from voiceassist.actions.answers import is_question, work_out
from voiceassist.actions.catalog import ACTIONS
from voiceassist.actions.display import Shown
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.impress import ImpressError
from voiceassist.actions.learning import Learning
from voiceassist.actions.library import Library
from voiceassist.actions.modes import Mode
from voiceassist.actions.runner import ActionRunner
from voiceassist.actions.timer import steps_in
from voiceassist.actions.timetable import Lesson
from voiceassist.audio.beeps import Beep
from voiceassist.core.commands import Command, slot_for
from voiceassist.core.hearing import Hearing, Name
from voiceassist.core.language import STILL_LOADING, STILL_WRITING, LanguageModel, weigh
from voiceassist.core.matcher import Decision, Match, Matcher, decide
from voiceassist.core.numbers import QUESTIONS, TEXT, example, find_answer
from voiceassist.core.recognition import Recognized, VoiceCheck
from voiceassist.core.replies import Replies
from voiceassist.core.rights import EVERYTHING, refusal
from voiceassist.core.text import normalize, words
from voiceassist.storage.database import Database

log = logging.getLogger(__name__)

_YES = {"yes", "yeah", "yep", "yup", "sure", "correct", "right", "ok", "okay", "affirmative"}
_NO = {"no", "nope", "nah", "cancel", "wrong", "nevermind"}
_ANSWER_EXTRAS = {"please", "thats", "it", "is", "i", "do", "did", "not", "thanks", "thank", "you"}
_POLL_SECONDS = 0.1
# Asleep, it looks at the sound four times a second, all of it at once. That saves most power.
_NAP_SECONDS = 0.25
_NAP_PARTS = 4  # how many parts the microphone delivers meanwhile
_FIRST_PREVIEW = 6_400  # samples of speech: 0.4 s
_PREVIEW = 11_200  # then every 0.7 s
# Without its name, only a very clear match may run. In a test, sentences from lessons reached 0.80
# ("Close the presentation with a thank you") and real commands started at 0.82.
_UNADDRESSED_RUN_SCORE = 0.85
# Hundreds of actions are easier to mix up than a few own commands, so be stricter with them.
_LIBRARY_RUN_SCORE = 0.85
_LIBRARY_ASK_SCORE = 0.72
_HOME_ADVANTAGE = 0.05
_CERTAINTY = {Decision.IGNORE: 0, Decision.ASK: 1, Decision.RUN: 2}
_CAPTION_WORDS = 3  # Shorter beginnings of a sentence may still become a command.
_ONLY_TRUSTED = "I only do that for a saved voice. Turn on Voice Recognition in Settings."
_HIDDEN = "•••"  # what the window shows in place of private words
_ABOUT_A_MODE = {"computer.run mode undo", "computer.run mode say"}  # They repeat what was said.
_BEEPS = {"done": Beep.DONE, "cancelled": Beep.DONE, "asked": Beep.ASKING}
# What the list of actions calls them.
_ANSWER, _STEPS = ("computer.run", "answer {text}"), ("computer.run", "timer steps {text}")


class State(Enum):
    STOPPED = "stopped"
    ASLEEP = "asleep"  # does nothing until its name is called
    WAITING = "waiting"  # listening for its name
    ATTENTIVE = "attentive"  # the next sentence is taken as a command or an answer
    HEARING = "hearing"
    THINKING = "thinking"
    SPEAKING = "speaking"


@dataclass(frozen=True)
class Heard:
    """Something was transcribed or typed."""

    text: str
    addressed: bool
    voice: str = ""  # who said it, if Voice Recognition is on


@dataclass(frozen=True)
class Preview:
    """The words so far, while someone is still speaking. Only for display."""

    text: str


@dataclass(frozen=True)
class Ignored:
    """Someone spoke whose voice is not saved. Their words were not even transcribed."""


@dataclass(frozen=True)
class Outcome:
    """What the assistant did about it."""

    kind: str  # done, asked, cancelled, failed, unknown, or reminder for what nobody asked for
    message: str
    match: Match | None = None


@dataclass(frozen=True)
class Problem:
    """Something went wrong outside a command, such as a lost microphone."""

    message: str


@dataclass(frozen=True)
class Notice:
    """Something worth knowing that did not stop anything, such as a slower replacement."""

    message: str


@dataclass(frozen=True)
class ModeChanged:
    """What it does with everything it hears, such as typing it. Empty when that has ended."""

    explanation: str


@dataclass(frozen=True)
class SettingsChanged:
    """An action changed them, so what shows them must look again."""


Event = (
    State
    | Heard
    | Preview
    | Ignored
    | Outcome
    | Problem
    | Notice
    | ModeChanged
    | SettingsChanged
    | Shown
)


@dataclass(frozen=True)
class _Question:
    """What it asked about, and what a "yes" does, if that is not the command itself."""

    match: Match
    said: "Said"  # what made it ask
    go_on: Callable[[], str] | None = None

    @property
    def is_guess(self) -> bool:
        """Whether this was "Did you mean…?"."""
        return self.match.decision is Decision.ASK and self.match.value is None and not self.go_on


@dataclass(frozen=True)
class Said:
    """One sentence, and what is known about it."""

    text: str  # without the name
    direct: bool  # said to the assistant, not to other people
    voice: str = ""  # the saved voice that said it
    how: str = "voice"  # or "talk" for the Talk button, or "typed"
    started: float = 0.0
    rights: str = EVERYTHING  # of that voice

    @property
    def is_trusted(self) -> bool:
        """From a saved voice that may do everything, or from whoever sits at the keyboard."""
        return self.rights == EVERYTHING if self.voice else self.how != "voice"


class Voice(Protocol):
    """Raises a ConnectionError if the speaker that was chosen for it is away."""

    def say(self, text: str, speed: float, volume: float, anywhere: bool = False) -> None: ...
    def beep(self, beep: Beep, volume: float) -> None: ...
    def check(self) -> None: ...
    def hush(self) -> None: ...


class Listener(Protocol):
    """What run() needs from the microphone."""

    frames: queue.Queue[np.ndarray]
    level: float

    @property
    def is_active(self) -> bool: ...
    def clear(self) -> None: ...


class Splitter(Protocol):
    keep_all: bool  # Deliver long speech in parts, instead of only its end.

    @property
    def is_speaking(self) -> bool: ...
    def feed(self, frame: np.ndarray) -> np.ndarray | None: ...
    def so_far(self) -> np.ndarray | None: ...
    def reset(self) -> None: ...


class Assistant:
    def __init__(
        self,
        database: Database,
        commands: list[Command],
        matcher: Matcher,
        runner: ActionRunner,
        speaker: Voice | None = None,
        transcribe: Callable[[np.ndarray], str] | None = None,
        on_event: Callable[[Event], None] = lambda _: None,
        clock: Callable[[], float] = time.monotonic,
        recognize: VoiceCheck | None = None,
        library: Library | None = None,
        others: Matcher | None = None,
        language: LanguageModel | None = None,
        may_be_called: Callable[[np.ndarray, Name], bool] | None = None,
        asleep: bool = False,
        reply_model: LanguageModel | None = None,
    ) -> None:
        """`commands` are the user's own, and `library` adds everything else. `others` finds what
        needs the name, apart from the own commands, so that it cannot get in their way.
        `language` understands free wording, and needs both of these. `may_be_called` is a quick
        check for the name. Without it, the assistant cannot sleep and wait to be called.
        `asleep` lets it begin that way."""
        self._database = database
        self._matcher = matcher
        self.runner = runner
        self._speaker = speaker
        self._transcribe = transcribe
        self._emit = on_event
        self._clock = clock
        self._recognize = recognize
        self._library = library
        self._others = others
        self._language = language
        self._reply_model = reply_model
        self._learning = Learning(database)
        self._may_be_called = may_be_called
        self._requests: queue.Queue[Callable[[], None]] = queue.Queue()
        self._stop = threading.Event()
        self._attentive_until = 0.0
        self._by_hand = False  # the Talk button started this
        self._question: _Question | None = None
        self._heard_at: float | None = None  # when the sentence ended that is being handled
        self._said: Said | None = None  # what it is carrying out
        self._last_action = ""  # of that, or of the last step in a routine
        self._has_news = False  # whether its reply says more than that it worked
        self._is_unheard = False  # because the speaker is away
        self._is_asleep = asleep
        self._is_outdated = False  # because of settings that only count from the start
        self.starts_again = False  # After run(), whoever built this one must build a new one.
        self._is_sure_who = True  # Whoever woke it with one short word may be someone else.
        self._mode: Mode | None = None
        self._mode_until = 0.0  # when it ends by itself
        self._explanation = ""  # what the window says about it
        self._state: State | None = None
        self._microphone: Listener | None = None
        self._until_preview = _FIRST_PREVIEW
        self.live_words = False  # May be switched from any thread.
        self._hears_someone = False
        runner.abilities.carry_out = self._take_step
        runner.abilities.think = self._think
        runner.abilities.can_think = self._can_think
        runner.abilities.will_think = self._will_think
        runner.abilities.speak = self._read_out
        runner.abilities.hush = self._hush
        runner.abilities.hears_someone = lambda: self._hears_someone
        runner.abilities.notify = self.notify
        runner.abilities.use_settings = self._use_settings
        self.load(commands)

    def __enter__(self) -> "Assistant":
        return self

    def __exit__(self, *_: object) -> None:
        """Let go of the models, which hold a lot of memory, and of everything else."""
        self.runner.close()
        if rest := getattr(self._transcribe, "rest", None):
            rest()
        if self._language:
            self._language.close()
        if self._reply_model and self._reply_model is not self._language:
            self._reply_model.close()

    # --- Safe to call from any thread -------------------------------------------------

    def stop(self) -> None:
        """Turn off completely."""
        self._stop.set()

    def sleep(self) -> None:
        """Only wait for its name from now on, which takes very little power."""
        self.run_later(self._fall_asleep)

    def wake(self) -> None:
        self.run_later(self._wake_up)

    @property
    def can_sleep(self) -> bool:
        return self._may_be_called is not None and self._may_sleep and self.mode != "button"

    @property
    def is_asleep(self) -> bool:
        return self._is_asleep

    @property
    def level(self) -> float:
        """How loud the microphone is right now, from 0 to 1."""
        microphone = self._microphone
        return microphone.level if microphone else 0.0

    def submit_text(self, text: str) -> None:
        """Handle typed text as if it had been addressed to the assistant."""
        self.run_later(lambda: self.handle(text, addressed=True, how="typed"))

    def press_talk(self) -> None:
        def talk() -> None:
            if self._mode and self._mode.reads_aloud:
                self._end_mode()
            self._wake_up()
            self._by_hand = True
            self._be_attentive()

        self.run_later(talk)

    def request_reload(self, commands: list[Command], starts_again: bool = False) -> None:
        """With `starts_again`, it also does that as soon as it is free."""

        def reload() -> None:
            self._is_outdated |= starts_again
            self.load(commands)

        self.run_later(reload)

    def announce(self, message: str) -> None:
        """Say something that nobody asked for, like a reply."""

        def say() -> None:
            self._emit(Outcome("done", message))
            self._say(message, beep=self._beep_for("done", has_news=False))

        self.run_later(say)

    def run_later(self, request: Callable[[], None]) -> None:
        """Do something on the assistant's own thread, between two sentences."""
        self._requests.put(request)

    def notify(self, message: str) -> None:
        """Show something until the next message, or hide the last one with ""."""
        self._emit(Notice(message))

    # --- Runs on the assistant's own thread -------------------------------------------

    def load(self, commands: list[Command]) -> None:
        """Use these commands of the user and the current settings from now on."""
        settings = self._database.all_settings()
        self._name = Name(settings["assistant.name"], settings["assistant.aliases"].split(","))
        self._replies = Replies(settings, self._reply_model)
        self.runner.abilities.answer = (
            self._answer if settings["replies.enabled"] and self._reply_model else None
        )
        self.mode = settings["assistant.mode"]
        self._may_sleep = settings["standby.enabled"]
        self._saved_voices_only = settings["recognition.mode"] == "voice"
        if self._recognize:
            self._recognize.reload()
        self._rights = {voice.name: voice.rights for voice in self._database.voices()}
        self._reply_seconds = settings["assistant.reply_seconds"]
        self._speak = settings["voice.enabled"]
        self._beeps = settings["voice.beeps"]
        self._speed = settings["voice.speed"]
        self._volume = settings["voice.volume"]
        self._matcher.run_score = settings["matcher.run_score"]
        self._matcher.ask_score = settings["matcher.ask_score"]
        self._own = ready = commands
        self._in_a_mode: dict[str, Command] = {}
        if self._library:
            self._library.reload()
            self._in_a_mode = self._library.in_a_mode()
            ready = self._library.ready(commands)
            if self._others:
                self._others.run_score = max(_LIBRARY_RUN_SCORE, settings["matcher.run_score"])
                self._others.ask_score = max(_LIBRARY_ASK_SCORE, settings["matcher.ask_score"])
                self._others.set_commands(self._library.others(commands))
        self._matcher.set_commands(ready)
        self.runner.reload()
        self._question = None
        if not self._is_asleep:
            self._offer_to_language()
        if self._transcribe:
            self._hear_words = Hearing(
                self._transcribe,
                self._name,
                self._is_command,
                self._only_lacks_the_name,
                self._is_clear_command,
            )
        hint = getattr(self._transcribe, "set_expected_phrases", None)
        if hint:
            # One phrase from each command first, so long lists still hint at every command.
            rounds = max((len(c.phrases) for c in ready), default=0)
            hint(
                self._name.shown,
                [
                    example(command.phrases[i])
                    for i in range(rounds)
                    for command in ready
                    if i < len(command.phrases)
                ],
            )

    def _offer_to_language(self) -> None:
        if self._language and self._library:
            self._language.offer(self._library.choices(self._own))
        if self._reply_model and self._reply_model is not self._language:
            self._reply_model.offer(())

    def run(self, microphone: Listener, splitter: Splitter) -> None:
        """Listen until stop() is called, or it is told to turn off, or it has to start again."""
        self._microphone = microphone
        if self._is_asleep and self.can_sleep:
            self._fall_asleep()
        else:
            self._wake_up()
            self._set_state(State.WAITING)
        try:
            while not self._stop.is_set():
                may_nap = self._is_asleep and microphone.frames.empty()
                if (
                    self._run_requests(_NAP_SECONDS if may_nap else 0)
                    or self._remind()
                    or self._leave_idle_mode(splitter)
                ):
                    # Its own voice or a slow action may have been recorded meanwhile.
                    microphone.clear()
                    splitter.reset()
                if self._is_outdated and self._is_free(splitter):
                    self.starts_again = True
                    return
                splitter.keep_all = self._mode is not None or self.runner.captions.is_on
                try:
                    sound = self._next_sound(microphone)
                except queue.Empty:
                    if not microphone.is_active:
                        self._emit(Problem("The microphone was disconnected."))
                        return
                    self._show_listening(splitter)
                    continue
                audio = splitter.feed(sound)
                if audio is None:
                    self._show_listening(splitter)
                    self._preview(microphone, splitter, sound.size)
                elif self._hear(audio):
                    microphone.clear()
                    splitter.reset()
                self._hears_someone = splitter.is_speaking
        finally:
            self._microphone = None
            if self.runner.is_timer_running:
                self.notify("The timer stopped too. It only runs while I'm on.")
            self._set_state(State.STOPPED)

    def _is_free(self, splitter: Splitter) -> bool:
        """Whether nobody would miss it for a few seconds."""
        is_in_use = splitter.is_speaking or self._is_attentive() or self.runner.is_busy
        return not (is_in_use or self._stop.is_set())

    def _use_settings(self, starts_again: bool) -> None:
        """After an action changed them."""
        self._is_outdated |= starts_again
        self.load(self._own)
        self._emit(SettingsChanged())

    def _next_sound(self, microphone: Listener) -> np.ndarray:
        sound = [microphone.frames.get(timeout=_POLL_SECONDS)]
        while self._is_asleep and len(sound) < _NAP_PARTS and not microphone.frames.empty():
            sound.append(microphone.frames.get())
        return np.concatenate(sound)

    def handle(
        self, text: str, addressed: bool = False, voice: str = "", how: str = "voice"
    ) -> Outcome | None:
        """Process one sentence. Returns None when it was not meant for the assistant.

        A recognized voice needs no name, but then only a clear match runs. Otherwise every
        sentence of a lecture would be answered with "I don't know that command".
        """
        command_text, named = self._name.split_off(text)
        attentive = self._is_attentive()
        direct = addressed or named or attentive
        if not direct and self.mode != "always" and not voice:
            self._emit(Heard(text, addressed=False))
            return None

        self._emit(Heard(text, addressed=True, voice=voice))
        if how == "voice" and attentive and self._by_hand:
            how = "talk"
        started = self._clock() if self._heard_at is None else self._heard_at
        said = Said(command_text, direct, voice, how, started, self._rights_of(voice))
        question, self._question = self._question if attentive else None, None
        self._attentive_until = 0.0
        if not words(command_text):
            if not named:
                return None
            outcome = Outcome("asked", "Yes?")
            self._emit(outcome)
            self._say(outcome.message, beep=self._beep_for(outcome.kind, has_news=False))
            self._be_attentive()
            return outcome
        if question and (outcome := self._take_answer(said, question, named)):
            return outcome
        return self._decide(said)

    def match(self, text: str) -> Match:
        """Score a sentence, as if it had been addressed, without doing anything."""
        return self._understand(self._name.split_off(text)[0], direct=True)

    def wait_for_language(self) -> None:
        """Until the language model is ready, if there is one. Listening doesn't need this."""
        if self._language:
            self._language.wait()
        if self._reply_model and self._reply_model is not self._language:
            self._reply_model.wait()

    def _hear(self, audio: np.ndarray) -> bool:
        """Transcribe and handle. Returns True if the assistant reacted."""
        self._heard_at = self._clock()
        try:
            if not self._is_asleep:
                return self._hear_awake(audio)
            if not self.runner.is_ringing:
                return self._hear_asleep(audio)
            # An alarm must be easy to stop. Everything else can wait until the morning.
            reacted = self._hear_awake(audio)
            if self._is_asleep:
                self._rest()
            return reacted
        finally:
            self._heard_at = None

    def _hear_awake(self, audio: np.ndarray) -> bool:
        attentive, captions = self._is_attentive(), self.runner.captions
        needs_talk = self.mode == "button" and not attentive and self._mode is None
        if self._transcribe is None or (needs_talk and not captions.is_on):
            return False
        if self._mode and self._mode.reads_aloud and not attentive:
            return self._hear_while_reading(self._mode, audio)
        voice = ""
        if self._saved_voices_only:
            who = self._who_is_speaking(audio, attentive and self._is_sure_who)
            if not who.accepted:
                self._emit(Ignored())
                return False
            voice, self._is_sure_who = who.name, True
        self._set_state(State.THINKING)
        # Somebody who only helps is never typed or written down, but may still give commands.
        if not attentive and self._rights_of(voice) == EVERYTHING:
            if self._mode:
                return self._hear_in_mode(self._mode, audio, voice)
            if captions.is_on and voice:
                return self._hear_besides(None, audio, voice, is_command=not needs_talk)
        if needs_talk:
            return False
        text = self._hear_words(audio)
        if attentive:
            # The answer began in time; do not let transcription time run the clock out.
            self._attentive_until = max(self._attentive_until, self._clock() + 1)
        return bool(text) and self.handle(text, voice=voice) is not None

    # --- Asleep -----------------------------------------------------------------------

    def _hear_asleep(self, audio: np.ndarray) -> bool:
        """Only its name wakes it, alone or with a command. "Ana was late today" does not.

        The name alone is too short to be sure whose voice it is. It may still wake it, because
        what is said next must then be proven to come from a saved voice.
        """
        if self._transcribe is None or self._may_be_called is None:
            return False
        if not self._may_be_called(audio, self._name):
            return False
        who = Recognized("", accepted=True, is_sure=True)
        if self._saved_voices_only:
            who = self._who_is_speaking(audio, short_answer=True)
            if not who.accepted:
                return False
        text = self._hear_words(audio, is_called=True)
        command, named = self._name.split_off(text)
        if words(command):
            is_clear = self._find(command, direct=True).decision is Decision.RUN
            named = named and is_clear and who.is_sure
        if not named:
            self._rest()
            return False
        self._wake_up()
        self._is_sure_who = who.is_sure
        return self.handle(text, voice=who.name) is not None

    def _fall_asleep(self) -> None:
        if not self.can_sleep:
            self._stop.set()
            return
        self._is_asleep = True
        self._question, self._attentive_until = None, 0.0
        self.runner.stop_ringing()
        self.runner.captions.end()
        self._end_mode()
        self._rest()
        self._set_state(State.ASLEEP)

    def _rest(self) -> None:
        """Give back the memory and the power that only a listening assistant needs."""
        if rest := getattr(self._transcribe, "rest", None):
            rest()
        if self._language and not self.runner.is_writing:
            self._language.rest()
        if self._reply_model and self._reply_model is not self._language:
            self._reply_model.rest()

    def _wake_up(self) -> None:
        if self._is_asleep:
            self._is_asleep = False
            self._offer_to_language()
            self._set_state(State.WAITING)

    # --- Typing or writing down everything that is said ----------------------------------

    def _hear_in_mode(self, mode: Mode, audio: np.ndarray, voice: str) -> bool:
        """Everything is for the mode, except for its own words such as "scratch that", and
        commands with the name."""
        if not mode.way_to_listen:
            return self._hear_besides(mode, audio, voice)
        listen = getattr(self._transcribe, mode.way_to_listen, self._transcribe)
        text = listen(audio)
        if not text:
            return False
        command, named = self._name.split_off(text)
        if known := self._in_a_mode.get(normalize(command)):
            self._emit(Heard(text, addressed=True, voice=voice))
            started = self._heard_at or self._clock()
            said = Said(command, True, voice, started=started, rights=self._rights_of(voice))
            self._perform(said, Match(Decision.RUN, 1.0, command, known))
            return True
        is_command = named and self._find(command, direct=True).decision is Decision.RUN
        if is_command or (named and not words(command)):
            return self.handle(text, voice=voice) is not None
        self._emit(Heard(_HIDDEN if mode.is_private else text, addressed=True, voice=voice))
        return self._give_to_mode(mode, text)

    def _hear_besides(
        self, mode: Mode | None, audio: np.ndarray, voice: str, is_command: bool = True
    ) -> bool:
        """Commands work as usual. The mode and the captions get everything else."""
        text = self._hear_words(audio)
        if text and is_command and self.handle(text, voice=voice) is not None:
            self.runner.captions.write("")  # Its first words may be there already.
            return True
        if getattr(self._transcribe, "knows_filipino", False):
            text = self._transcribe.written(audio)
        self.runner.captions.write(text)
        return bool(text) and mode is not None and self._give_to_mode(mode, text)

    def _hear_while_reading(self, mode: Mode, audio: np.ndarray) -> bool:
        """It mostly hears itself, so all it understands is "stop", and anyone may say that."""
        text = getattr(self._transcribe, "plain", self._transcribe)(audio)
        return bool(text) and self._give_to_mode(mode, text)

    def _give_to_mode(self, mode: Mode, text: str) -> bool:
        """Returns True if it had to say something about it."""
        self._mode_until = self._clock() + mode.patience
        try:
            shown = mode.take(text)
        except ActionError as error:
            self._emit(Outcome("failed", _HIDDEN if mode.speaks else str(error)))
            beep = self._beep_for("failed", has_news=True)
            self._say(str(error), is_reply=not mode.speaks, beep=beep)
            return True  # The microphone heard that too.
        if shown and mode.speaks:
            self._emit(Outcome("done", _HIDDEN))
            self._say(shown, is_reply=False)
            return True
        if shown:
            self._emit(Outcome("done", shown))
        return False  # Nothing that was said meanwhile may get lost.

    def _follow_mode(self) -> None:
        """Tell the window if one began or ended, or the captions."""
        if is_other := self.runner.mode is not self._mode:
            self._mode = mode = self.runner.mode
            self._mode_until = self._clock() + mode.patience if mode else 0
        parts = self._mode and self._mode.explanation, self.runner.captions.explanation
        explanation = " ".join(filter(None, parts))
        if is_other or explanation != self._explanation:
            self._explanation = explanation
            self._emit(ModeChanged(explanation))

    def _end_mode(self) -> str:
        result = self.runner.end_mode()
        self._follow_mode()
        return result

    def _leave_idle_mode(self, splitter: Splitter) -> bool:
        """End a mode that was forgotten, before it types what others say. True if it did."""
        if self.runner.captions.is_forgotten:
            self.runner.captions.end()
            self._follow_mode()
        if self._mode and self._mode.is_over:
            self._end_mode()
            return True
        if not self._mode or self._clock() < self._mode_until or splitter.is_speaking:
            return False
        message = f"It was quiet for a while, so I stopped. {self._end_mode()}".strip()
        self._emit(Outcome("done", message))
        self._say(message)
        return True

    # --- Who and what -------------------------------------------------------------------

    def _rights_of(self, voice: str) -> str:
        return self._rights.get(voice, EVERYTHING)

    def _who_is_speaking(self, audio: np.ndarray, short_answer: bool) -> Recognized:
        """The saved voice. Nobody is accepted if this cannot be checked."""
        if self._recognize is None:
            return Recognized()
        try:
            return self._recognize(audio, short_answer)
        except Exception as error:  # Never let everyone in because the check broke.
            log.exception("Could not check the voice")
            self._emit(Problem(f"Voice Recognition isn't working: {error}"))
            return Recognized()

    def _preview(self, microphone: Listener, splitter: Splitter, samples: int) -> None:
        """Show the words so far about once a second.

        A preview only starts while someone is speaking and takes less time than the pause
        that ends a command, so it does not make commands slower.
        """
        if not splitter.is_speaking:
            self._until_preview = _FIRST_PREVIEW
            return
        self._until_preview -= samples
        if self._until_preview > 0 or not microphone.frames.empty():
            return
        if self._transcribe is None or self._is_asleep:
            return
        if self._mode and (self._mode.is_private or self._mode.reads_aloud):
            return
        attentive = self._is_attentive()
        is_for_home = self.live_words and (self.mode != "button" or attentive)
        is_typed = self._mode is not None and bool(self._mode.way_to_listen)
        is_for_class = self.runner.captions.is_on and not attentive and not is_typed
        audio = splitter.so_far() if is_for_home or is_for_class else None
        if audio is None:
            return
        self._until_preview = _PREVIEW
        who = self._who_is_speaking(audio, True) if self._saved_voices_only else Recognized()
        if self._saved_voices_only and not who.accepted:
            return
        text = getattr(self._transcribe, "preview", self._transcribe)(audio)
        if text and is_for_home:
            self._emit(Preview(text))
        if is_for_class and who.is_sure and self._may_be_shown(text, who.name):
            self.runner.captions.write(text, is_finished=False)

    def _may_be_shown(self, text: str, voice: str) -> bool:
        """Whether the class may read the beginning of this sentence. Commands are not for them."""
        if self._rights_of(voice) != EVERYTHING or len(words(text)) < _CAPTION_WORDS:
            return False
        return not self._name.split_off(text)[1] and not _is_clear(self._find(text, direct=False))

    def _find(self, text: str, direct: bool) -> Match:
        """The command that fits best. What needs its name only wins if it fits clearly better."""
        ready = self._matcher.match(text)
        if not direct or self._others is None:
            return ready
        other = self._others.match(text)
        if ready.decision is Decision.RUN and other.score < ready.score + _HOME_ADVANTAGE:
            return ready
        best = max(ready, other, key=lambda match: (_CERTAINTY[match.decision], match.score))
        return best if best.decision is Decision.RUN else self._as_taught(text) or best

    def _as_taught(self, text: str) -> Match | None:
        """What the user said yes to before, for these very words. Only after the name."""
        if self._others is None or not (phrase := self._learning.meaning_of(text)):
            return None
        meant = max(
            self._matcher.match(phrase),
            self._others.match(phrase),
            key=lambda match: match.score,
        )
        return meant if meant.score == 1 else None  # The phrase may be gone by now.

    def _is_command(self, text: str) -> bool:
        is_known = self._find(text, direct=True).decision is not Decision.IGNORE
        return is_known or bool(work_out(text) or steps_in(text))

    def _is_clear_command(self, text: str) -> bool:
        return self._find(text, direct=True).decision is Decision.RUN

    def _only_lacks_the_name(self, text: str) -> bool:
        """Whether this is a clear command that does nothing, because nobody said the name."""
        if self._is_attentive() or self._find(text, direct=True).decision is not Decision.RUN:
            return False
        works_without = self.mode == "always" or self._saved_voices_only
        return not (works_without and _is_clear(self._find(text, direct=False)))

    def _understand(self, text: str, direct: bool) -> Match:
        """The same, but if no phrase fits well, the language model may work out what is meant.

        Only if the assistant was addressed. In a lecture, it would find a wish in every sixth
        sentence, such as "Draw a heart in the middle of the paper".
        """
        if direct and (sum_ := self._as_a_whole(text, _ANSWER, work_out)):
            return sum_
        match = self._find(text, direct)
        if not direct:
            return match
        # "Set a timer for 5 minutes, then 3 minutes" also looks like a timer for 5 minutes.
        is_open = match.decision is not Decision.RUN or match.command.action == "timer.start"
        if is_open and (steps := self._as_a_whole(text, _STEPS, steps_in)):
            return steps
        if match.decision is Decision.RUN:
            return match
        self._set_state(State.THINKING)
        if self._language and self._others and (idea := self._language(text)):
            candidates = weigh(idea, [*self._matcher.rank(text), *self._others.rank(text)], text)
            match = decide(candidates, self._others.run_score, self._others.ask_score)
        is_unknown = match.decision is Decision.IGNORE
        return (is_unknown and self._as_a_whole(text, _ANSWER, is_question)) or match

    def _as_a_whole(
        self, text: str, action: tuple[str, str], fits: Callable[[str], object]
    ) -> Match | None:
        """What is too free for a list of phrases: sums, questions, and a timer with steps."""
        item = self._library.find(*action) if self._library else None
        if item is None or not fits(text):
            return None
        return Match(Decision.RUN, 1.0, text, item.command(item.phrases), value=text)

    def _read_out(self, text: str) -> None:
        """Speak on another thread, whether replies are spoken or not: this was asked for."""
        if self._speaker is None:
            raise ActionError("I don't have a voice right now.")
        try:
            if text:
                self._speaker.say(text, self._speed, self._volume)
            else:
                self._speaker.check()
        except ConnectionError as error:
            raise ActionError(f"{error}.") from None

    def _hush(self) -> None:
        if self._speaker:
            self._speaker.hush()

    def _think(self, *task: Any) -> str:
        """What the AI model writes, or "" without one: see LanguageModel.write. Other threads may
        use this too."""
        try:
            return (self._language.write(*task) if self._language else None) or ""
        except TimeoutError:
            raise ActionError(STILL_WRITING) from None

    def _can_think(self) -> bool:
        return self._language is not None and self._language.is_ready

    def _answer(self, task: str, text: str, tokens: int) -> str:
        """Answer questions without enabling action selection or background writing."""
        if written := self._replies.write(task, text, tokens):
            return written
        if self._reply_model and self._reply_model.is_getting_ready and not self._can_think():
            raise ActionError(STILL_LOADING)
        if self._reply_model is self._language:
            raise ActionError(STILL_WRITING)
        return self._think(task, text, tokens, "", 0)

    def _will_think(self) -> bool:
        return self._language is not None and self._language.is_getting_ready

    # --- Deciding and doing ---------------------------------------------------------------

    def _decide(self, said: Said) -> Outcome | None:
        match = self._understand(said.text, said.direct)
        if not said.direct and (
            not _is_clear(match) or (said.voice and self._refusal(said, match))
        ):
            return None  # Ordinary speech: never interrupt, never save it.
        if match.decision is Decision.IGNORE:
            message = STILL_LOADING if self._will_think() else "Sorry, I don't know that command."
            return self._finish("unknown", message, said, match)
        if missing := _missing(match):
            return self._ask(self._ask_for(match.command, missing), said, match)
        if match.decision is Decision.ASK:
            return self._ask(f"Did you mean: {match.phrase}?", said, match)
        if self._learning.meaning_of(said.text) == match.phrase:
            self._learning.confirm(said.text, match.phrase)  # Those in use are kept longest.
        question = self._library.question(match.command) if self._library else ""
        return self._ask(question, said, match) if question else self._perform(said, match)

    def _ask_for(self, command: Command, missing: str) -> str:
        return self._library.ask_for(command, missing) if self._library else QUESTIONS[missing]

    def _ask(
        self, question: str, said: Said, match: Match, go_on: Callable[[], str] | None = None
    ) -> Outcome:
        """Ask first. A "yes" or what was missing carries it out."""
        if reason := self._refusal(said, match):
            return self._finish("failed", reason, said, match)
        outcome = self._finish("asked", question, said, match)
        self._question = _Question(match, said, go_on)
        self._by_hand = said.how == "talk"
        self._be_attentive()
        return outcome

    def _take_answer(self, said: Said, question: _Question, named: bool) -> Outcome | None:
        """Do what was asked about. None if this was no answer, but a new command."""
        answer, match = _yes_or_no(said.text), question.match
        if answer is not None:
            self._learn(question, said, answer)
        if answer is False:
            return self._finish("cancelled", "Okay, never mind.", said, match)
        if missing := _missing(match):
            if missing == TEXT and named and self._is_command(said.text):
                return None  # "Ana, next slide" is not what to search for.
            value = find_answer(missing, said.text)
            if value is None:
                return None
            match = replace(match, value=value)
        elif answer is None:
            return None
        return self._perform(said, match, question.go_on)

    def _learn(self, question: _Question, answer: Said, is_right: bool) -> None:
        """Remember what was meant, but only from people it knows."""
        asked, match = question.said, question.match
        if not question.is_guess or not (asked.is_trusted and answer.is_trusted):
            return
        if not is_right:
            self._learning.reject(asked.text)
        elif _missing(match) or (self._library and self._library.is_private(match.command)):
            return
        elif self._learning.confirm(asked.text, match.phrase):
            self.notify(f"From now on, “{asked.text.strip()}” means “{match.phrase}”.")

    def _refusal(self, said: Said, match: Match) -> str:
        """Why this person may not do that, or "" if they may."""
        if (command := match.command) is None:
            return ""
        needs_trust = self._library is not None and self._library.needs_trust(command)
        if said.voice:
            return refusal(said.voice, said.rights, command.action, command.target, needs_trust)
        return _ONLY_TRUSTED if needs_trust and not said.is_trusted else ""

    def _perform(self, said: Said, match: Match, go_on: Callable[[], str] | None = None) -> Outcome:
        """Carry out a command, or with `go_on` what somebody just said yes to."""
        command: Command = match.command  # type: ignore[assignment]  # set for RUN and ASK
        if reason := self._refusal(said, match):
            return self._finish("failed", reason, said, match)
        self._set_state(State.THINKING)
        self._said, self._last_action = said, command.action
        self._has_news = self._tells(command)
        mode = self.runner.mode
        is_secret = mode is not None and mode.speaks and _name_of(command) in _ABOUT_A_MODE
        try:
            reply = go_on() if go_on else self.runner.run(command, match.value)
        except NeedsYes as risk:
            return self._ask(str(risk), said, match, risk.go_on)
        except (ActionError, ImpressError) as error:
            return self._finish("failed", str(error), said, match)
        except Exception:
            log.exception("Action %s failed", command.action)
            return self._finish("failed", "Something went wrong with that.", said, match)
        finally:
            self._said = None
            self._follow_mode()
        reply = self._reply(match, reply, is_secret)
        outcome = self._finish("done", reply, said, match, is_secret)
        if self._last_action == "assistant.off":
            self._stop.set()
        elif self._last_action == "assistant.stop":
            self._fall_asleep()
        elif self._last_action == "assistant.wake":
            self._wake_up()
        return outcome

    def _take_step(self, text: str, remember: bool = False) -> str:
        """One step of a routine, as text. Only an exact command, and never one that asks.

        With `remember`, the history gets it too, as if it had been said on its own.
        """
        match = self._find(text, direct=True)
        if match.decision is not Decision.RUN or match.command is None or _missing(match):
            raise ActionError(f"I don't know the step “{text}”.")
        if self._library and self._library.question(match.command):
            raise ActionError(f"“{text}” needs a yes, so it can't be a step.")
        if self._said and (reason := self._refusal(self._said, match)):
            raise ActionError(reason)
        try:
            reply = self.runner.run(match.command, match.value)
        except NeedsYes:
            raise ActionError(f"“{text}” needs a yes, so it can't be a step.") from None
        self._last_action = match.command.action  # It falls asleep after all steps are done.
        self._has_news |= self._tells(match.command)
        reply = self._reply(match, reply)
        if remember and self._said:
            self._database.add_history(
                text,
                match.phrase,
                match.score,
                "done",
                voice=self._said.voice,
                how=self._said.how,
                action=_name_of(match.command),
                reply=reply,
            )
        return reply

    def _reply(self, match: Match, result: str, is_secret: bool = False) -> str:
        command = match.command
        if command is None:
            return result
        item = self._library.find(command.action, command.target) if self._library else None
        protected = item and (item.is_private or item.needs_trust or item.asks_first)
        conversation = command.action == "assistant.say" or command.target.startswith("greet ")
        exact = (
            is_secret
            or self._mode is not None
            or bool(protected)
            or (not conversation and self._tells(command))
        )
        # The matched phrase can include free text, even a word from a window title.
        # For actions only use a description and the report from the runner.
        request = (
            match.phrase
            if conversation
            else (item.title if item else ACTIONS[command.action].label)
        )
        return self._replies.after(command, match.value, request, result, exact=exact)

    def _remind(self) -> bool:
        """Say what is due now, such as "Time is up!". Returns True if it spoke."""
        if warning := self.runner.warning():
            self._emit(Outcome("done", warning))
            self._say(warning, is_reply=False, anywhere=True)
            return True
        message = self.runner.reminder()
        if message:
            self._emit(Outcome("reminder", message))
            self._say(message, is_reply=False, anywhere=True)
            if self.runner.is_ringing:
                self._be_attentive()  # "Stop" or "snooze" is enough.
            elif self._is_asleep:
                self._rest()  # The AI model may have finished what it still had to write.
            return True
        lesson = self.runner.lesson()
        return lesson is not None and self._offer(lesson)

    def _offer(self, lesson: Lesson) -> bool:
        """Ask whether to do the routine that belongs to a lesson. A "yes" is enough."""
        match = self._find(lesson.routine, direct=True)
        if match.decision is not Decision.RUN or match.score < 1:
            return False  # The routine is gone by now.
        name = lesson.routine[:1].lower() + lesson.routine[1:]
        can_ask = not self._is_asleep and self._mode is None
        how = f"Should I {name}?" if can_ask else f"Say “{self._name.shown}, {name}”."
        message = f"It is time for {lesson.class_name}. {how}"
        self._emit(Outcome("reminder", message))
        self._say(message, is_reply=False, anywhere=True)
        if can_ask:
            self._question = _Question(match, Said(lesson.routine, direct=True))
            self._be_attentive()
        return True

    def _finish(
        self, kind: str, message: str, said: Said, match: Match, is_secret: bool = False
    ) -> Outcome:
        """Save it and answer. If the message `is_secret`, it is only said aloud."""
        command, heard, phrase, reply = match.command, said.text, match.phrase, message
        if is_secret:
            reply = "…"
        if command and self._library and self._library.is_private(command):
            if isinstance(match.value, str):
                phrase, reply = (text.replace(match.value, "…") for text in (phrase, reply))
            heard = phrase
            if kind == "done" and reply:
                reply = "…"  # It may repeat what was typed.
        self._database.add_history(
            heard,
            phrase,
            match.score,
            kind,
            voice=said.voice,
            how=said.how,
            action=_name_of(command) if command else "",
            reply=reply,
            seconds=self._clock() - said.started,
        )
        outcome = Outcome(kind, _HIDDEN if is_secret else message, match)
        self._emit(outcome)
        has_news = kind in ("asked", "failed") or (kind == "done" and self._has_news)
        self._say(message, is_reply=not is_secret, beep=self._beep_for(kind, has_news))
        return outcome

    def _tells(self, command: Command) -> bool:
        return self._library.tells(command) if self._library else ACTIONS[command.action].tells

    def _beep_for(self, kind: str, has_news: bool) -> Beep | None:
        """The sound in place of a reply, if the user wants that. News still need words, unless
        replies are not spoken at all."""
        if not self._beeps or (has_news and self._speak):
            return None
        return _BEEPS.get(kind, Beep.FAILED)

    def _say(
        self,
        text: str,
        is_reply: bool = True,
        beep: Beep | None = None,
        anywhere: bool = False,
    ) -> None:
        """Speak, unless replies are switched off. A timer would be useless without a sound.

        A reply can be a `beep` instead. What may be heard `anywhere` comes from the default speaker
        if the chosen one is away.
        """
        if not (text and self._speaker) or (is_reply and not (self._speak or beep)):
            return
        if self._mode and text == self._mode.being_read:
            return
        self._set_state(State.SPEAKING)
        try:
            if is_reply and beep:
                self._speaker.beep(beep, self._volume)
            else:
                self._speaker.say(text, self._speed, self._volume, anywhere)
        except ConnectionError as error:
            self.notify(f"{error}, so my replies are only shown.")
            self._is_unheard = True
        except Exception as error:  # A missing speaker must not stop the assistant.
            log.exception("Could not speak")
            self._emit(Problem(f"I couldn't play my voice: {error}"))
        else:
            if self._is_unheard and not anywhere:
                self.notify("")
                self._is_unheard = False

    def _be_attentive(self) -> None:
        self._attentive_until = self._clock() + self._reply_seconds

    def _is_attentive(self) -> bool:
        return self._clock() < self._attentive_until

    def _run_requests(self, wait: float = 0) -> bool:
        """Do what other threads asked for. `wait` is how long the first one may take to come."""
        ran = False
        with contextlib.suppress(queue.Empty):
            while not self._stop.is_set():
                self._requests.get(timeout=0 if ran else wait)()
                ran = True
        return ran

    def _show_listening(self, splitter: Splitter) -> None:
        if self._is_asleep:
            self._set_state(State.ASLEEP)
        elif splitter.is_speaking:
            self._set_state(State.HEARING)
            if self._is_attentive():
                self._attentive_until = max(self._attentive_until, self._clock() + 1)
        elif self._is_attentive():
            self._set_state(State.ATTENTIVE)
        else:
            self._question = None
            self._by_hand = False
            self._set_state(State.WAITING)

    def _set_state(self, state: State) -> None:
        if state is not self._state:
            self._state = state
            self._emit(state)


def _is_clear(match: Match) -> bool:
    """Whether this may run without the name."""
    return match.decision is Decision.RUN and match.score >= _UNADDRESSED_RUN_SCORE


def _name_of(command: Command) -> str:
    """What the history calls it."""
    return f"{command.action} {command.target}".strip()


def _missing(match: Match) -> str:
    """The number or text that still has to be said, as in "set a timer", or ""."""
    command = match.command
    return slot_for(command.action, command.target) if command and match.value is None else ""


def _yes_or_no(text: str) -> bool | None:
    """Only a plain answer counts: "okay next slide" is a new command, not a yes."""
    said = set(words(text))
    if said & _NO and said <= _NO | _ANSWER_EXTRAS:
        return False
    if said & _YES and "not" not in said and said <= _YES | _ANSWER_EXTRAS:
        return True
    return None
