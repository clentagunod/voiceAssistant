"""Builds a ready-to-use assistant from the saved settings. Shared by the CLI and the GUI."""

import gc
import re
from collections.abc import Callable
from contextlib import contextmanager

from voiceassist import accessibility
from voiceassist.core.assistant import Assistant, Event, Notice
from voiceassist.core.commands import Command, load_commands
from voiceassist.model_list import BASIC, CHOSEN_BY, LANGUAGE, PARTS, ModelFile, find_model
from voiceassist.models import ModelError, delete_model, missing_models
from voiceassist.paths import commands_path, data_dir, database_path, models_dir
from voiceassist.storage.database import Database
from voiceassist.storage.upgrade import bring_over_lessons

_NO_FILIPINO = (
    "I can't understand Filipino with this model, so I write everything down as English. Choose "
    "Large Turbo on the Models page."
)


class MicrophoneError(RuntimeError):
    """The microphone could not be opened."""


def open_database() -> Database:
    """The user's data, with everything that an older version saved."""
    database = Database(database_path())
    bring_over_lessons(database, data_dir())
    return database


def own_commands() -> list[Command]:
    return load_commands(commands_path())


def parts_for_start(database: Database) -> list[str]:
    """What has to be here before the assistant can start, with the models that were chosen."""
    chosen = database.get("whisper.model"), database.get("voice.model")
    return [BASIC, *(key for key in chosen if key in PARTS)]  # A voice can be the user's own file.


def missing_for_start(database: Database) -> list[ModelFile]:
    return missing_models(models_dir(), *parts_for_start(database))


def parts_in_use(database: Database) -> set[str]:
    """Everything that the saved settings need, and the user's own voice file, if it is chosen."""
    parts = {*parts_for_start(database), database.get("voice.model")}
    if database.get("language.enabled"):
        parts.add(database.get("language.model"))
    if database.get("replies.enabled"):
        parts.add(database.get("replies.model"))
    if database.get("recognition.mode") == "voice":
        parts.add("recognition")
    if database.get("compute.device") == "hardware":
        parts.add("gpu")
    return parts


def use_model(database: Database, key: str) -> None:
    """Choose a model. A running assistant keeps its own until it is started again."""
    model = find_model(key)
    if model is None or model.job not in CHOSEN_BY:
        raise ModelError(f"“{key}” is not a model to choose")
    if missing_models(models_dir(), key):
        raise ModelError(f"{model.name} is not downloaded yet")
    database.set(CHOSEN_BY[model.job], key)
    if model.job == LANGUAGE:
        database.set("language.enabled", True)


def remove_model(database: Database, key: str) -> None:
    """Delete a model, unless the next start would need it."""
    if key in parts_in_use(database):
        raise ModelError("This is in use. Choose another one, or switch off what needs it, first")
    delete_model(models_dir(), key)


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
    if missing_for_start(database):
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
        from voiceassist.audio.transcriber import ENGLISH, FILIPINO, Transcriber
        from voiceassist.audio.wake import NameSpotter

        may_be_called = NameSpotter(models_dir() / "whisper-tiny.en")
        transcriber = Transcriber(
            models_dir() / database.get("whisper.model"),
            database.get("whisper.threads"),
            hardware=database.get("compute.device") == "hardware",
            notify=lambda message: on_event(Notice(message)),
            spoken={
                "english": (ENGLISH,),
                "filipino": (FILIPINO,),
                "both": (ENGLISH, FILIPINO),
            }[database.get("speech.language")],
        )
        if database.get("speech.language") != "english" and not transcriber.knows_filipino:
            on_event(Notice(_NO_FILIPINO))
        recognize = load_voice_check(database)
        if database.get("recognition.mode") == "voice":
            require_recognition_model()
            recognize.require_a_voice()
    embedder = Embedder(models_dir() / "minilm")

    def notify(message: str) -> None:
        on_event(Notice(message))

    language = reply_model = None
    if database.get("language.enabled"):
        language = load_language_model(database, notify)
    if database.get("replies.enabled"):
        same_model = database.get("language.model") == database.get("replies.model")
        if database.get("language.enabled") and same_model:
            reply_model = language
        else:
            reply_model = load_language_model(database, notify, "replies")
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
        reply_model=reply_model,
        may_be_called=may_be_called,
        asleep=asleep,
    )


def load_language_model(
    database: Database, notify: Callable[[str], None], purpose: str = "language"
):
    """None if it isn't downloaded, because everything else works without it."""
    from voiceassist.core.language import LanguageModel

    model = database.get(f"{purpose}.model")
    if missing_models(models_dir(), model):
        effect = "I'll use saved replies" if purpose == "replies" else "only the phrases count"
        notify(
            f"{model} isn't downloaded, so {effect}. Get it in Settings or run "
            f"voiceassist setup {purpose}."
        )
        return None
    program, weights = (models_dir() / file.path for file in PARTS[model])
    return LanguageModel(
        next(program.glob("*/llama-server"), program),
        weights,
        database.get("whisper.threads"),
        use_card=database.get("compute.device") == "hardware",
        notify=notify,
    )


def load_speaker(database: Database):
    return load_voice(database.get("voice.model"), lambda: database.get("audio.speaker"))


def load_voice(name: str, chosen: Callable[[], str] = str):
    """`chosen` gives the key of the speaker it comes from."""
    from voiceassist.audio.speaker import Speaker

    if not re.fullmatch(r"[\w-]+", name):
        raise ModelError(f"“{name}” is not a valid voice name")
    path = models_dir() / "piper" / f"{name}.onnx"
    if not path.is_file():
        raise ModelError(f"The voice “{name}” was not found in {path.parent}")
    return Speaker(path, chosen)


def require_recognition_model() -> None:
    if missing_models(models_dir(), "recognition"):
        raise ModelError(
            "Voice recognition is not downloaded yet. Get it in Settings, or run: "
            "voiceassist setup recognition"
        )


def load_voiceprinter():
    from voiceassist.audio.voiceprint import VoicePrinter

    return VoicePrinter(models_dir() / PARTS["recognition"][0].path)


def load_voice_check(database: Database):
    from voiceassist.core.recognition import VoiceCheck, load_reference_voices

    return VoiceCheck(database, load_voiceprinter(), load_reference_voices())


def keep_listening(
    database: Database,
    on_event: Callable[[Event], None],
    begin: Callable[[Assistant], bool],
    before_again: Callable[[], None],
    *,
    speak: bool = True,
    asleep: bool = False,
) -> None:
    """Build an assistant and let it listen until it is turned off.

    If it has to start again for changed settings, this builds a new one. `begin` gets every new
    one and tells whether it may listen. `before_again` is called before another one is loaded.
    """
    again = False
    while True:
        with build_assistant(database, on_event, speak=speak, asleep=asleep) as assistant:
            if again and not asleep:
                assistant.announce("I'm ready again.")
            if begin(assistant):
                listen(assistant, database)
        if not assistant.starts_again:
            return
        again, asleep = True, assistant.is_asleep
        before_again()
        del assistant
        gc.collect()  # The next one loads the same large models, and both may not fit.


def listen(assistant: Assistant, database: Database) -> None:
    """Open the microphone and run the assistant until it is turned off."""
    from voiceassist.audio.recorder import SentenceSplitter, SpeechDetector

    softest = database.get("audio.quiet_limit") / 100
    splitter = SentenceSplitter(SpeechDetector(), database.get("audio.pause_ms"), softest)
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
