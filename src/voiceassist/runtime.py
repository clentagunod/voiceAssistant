"""Builds a ready-to-use assistant from the saved settings. Shared by the CLI and the GUI."""

import re
from collections.abc import Callable
from contextlib import contextmanager

from voiceassist import accessibility, autostart
from voiceassist.core.assistant import Assistant, Event, Notice
from voiceassist.core.commands import Command, load_commands
from voiceassist.models import EXTRA_FILES, ModelError, missing_models
from voiceassist.paths import commands_path, data_dir, database_path, models_dir
from voiceassist.storage.database import Database
from voiceassist.storage.upgrade import bring_over_lessons


class MicrophoneError(RuntimeError):
    """The microphone could not be opened."""


def open_database() -> Database:
    """The user's data, with everything that an older version saved."""
    database = Database(database_path())
    bring_over_lessons(database, data_dir())
    return database


def apply_outside(database: Database) -> None:
    """Do what the settings say about this computer, apart from the assistant itself."""
    autostart.switch(database.get("window.autostart"))
    accessibility.apply(database)


def own_commands() -> list[Command]:
    return load_commands(commands_path())


def build_assistant(
    database: Database,
    on_event: Callable[[Event], None] = lambda _: None,
    *,
    listen: bool = True,
    speak: bool = True,
    asleep: bool = False,
) -> Assistant:
    """Load only what is needed. Heavy imports happen here so that --help stays instant.

    With `asleep`, it begins by waiting for its name.
    """
    if missing_models(models_dir()):
        raise ModelError("The voice models are not downloaded yet. Run: voiceassist setup")
    from voiceassist.actions.library import Library
    from voiceassist.actions.runner import ActionRunner
    from voiceassist.core.embedder import Embedder
    from voiceassist.core.matcher import Matcher

    commands = own_commands()
    accessibility.apply(database)  # The desktop may have forgotten it since the last time.
    speaker = transcriber = recognize = may_be_called = None
    if speak:
        speaker = load_speaker(database)
    if listen:
        from voiceassist.audio.transcriber import Transcriber
        from voiceassist.audio.wake import NameSpotter

        may_be_called = NameSpotter(models_dir() / "whisper-tiny.en")
        transcriber = Transcriber(
            models_dir() / "whisper-small.en",
            database.get("whisper.threads"),
            hardware=database.get("compute.device") == "hardware",
            notify=lambda message: on_event(Notice(message)),
        )
        recognize = load_voice_check(database)
        if database.get("recognition.mode") == "voice":
            require_recognition_model()
            recognize.require_a_voice()
    embedder = Embedder(models_dir() / "minilm")
    language = None
    if database.get("language.enabled"):
        language = load_language_model(database, lambda message: on_event(Notice(message)))
    scores = database.get("matcher.run_score"), database.get("matcher.ask_score")
    library = Library(database)
    return Assistant(
        database,
        commands,
        Matcher(embedder, *scores),
        ActionRunner(database, may_open=library.may_open, show=on_event),
        speaker,
        transcriber,
        on_event,
        recognize=recognize,
        library=library,
        others=Matcher(embedder, *scores),
        language=language,
        may_be_called=may_be_called,
        asleep=asleep,
    )


def load_language_model(database: Database, notify: Callable[[str], None]):
    """None if it isn't downloaded, because everything else works without it."""
    from voiceassist.core.language import LanguageModel

    if missing_models(models_dir(), "language"):
        notify(
            "The AI model is not downloaded yet, so only the phrases count. Get it in Settings, or "
            "run: voiceassist setup language"
        )
        return None
    program, weights = (models_dir() / file.path for file in EXTRA_FILES["language"])
    return LanguageModel(
        next(program.glob("*/llama-server"), program),
        weights,
        database.get("whisper.threads"),
        use_card=database.get("compute.device") == "hardware",
        notify=notify,
    )


def load_speaker(database: Database):
    from voiceassist.audio.speaker import Speaker

    name = database.get("voice.model")
    if not re.fullmatch(r"[\w-]+", name):
        raise ModelError(f"“{name}” is not a valid voice name")
    path = models_dir() / "piper" / f"{name}.onnx"
    if not path.is_file():
        raise ModelError(f"The voice “{name}” was not found in {path.parent}")
    return Speaker(path)


def require_recognition_model() -> None:
    if missing_models(models_dir(), "recognition"):
        raise ModelError(
            "Voice recognition is not downloaded yet. Get it in Settings, or run: "
            "voiceassist setup recognition"
        )


def load_voiceprinter():
    from voiceassist.audio.voiceprint import VoicePrinter

    return VoicePrinter(models_dir() / EXTRA_FILES["recognition"][0].path)


def load_voice_check(database: Database):
    from voiceassist.core.recognition import VoiceCheck, load_reference_voices

    return VoiceCheck(database, load_voiceprinter(), load_reference_voices())


def listen(assistant: Assistant, database: Database) -> None:
    """Open the microphone and run the assistant until it is turned off."""
    from voiceassist.audio.recorder import SentenceSplitter, SpeechDetector

    splitter = SentenceSplitter(SpeechDetector(), database.get("audio.pause_ms"))
    with open_microphone(database, assistant) as microphone:
        assistant.run(microphone, splitter)


@contextmanager
def open_microphone(database: Database, assistant: Assistant | None = None, key: str | None = None):
    """The microphone from the settings, or the one with this key. Closed again afterwards.

    Only an assistant may continue with another microphone while the chosen one is away.
    """
    import sounddevice

    from voiceassist.audio.devices import make_microphone

    options = {}
    if assistant:
        options = {
            "keep_listening": database.get("audio.if_away") == "default",
            "notify": assistant.notify,
            "later": assistant.run_later,
        }
    try:
        microphone = make_microphone(
            database.get("audio.microphone") if key is None else key,
            connect_headset=database.get("audio.connect_headset"),
            **options,
        )
        microphone.__enter__()
    except (sounddevice.PortAudioError, ConnectionError, ValueError) as error:
        raise MicrophoneError(f"Could not open the microphone: {error}") from error
    try:
        yield microphone
    finally:
        microphone.__exit__()
