"""Terminal control: python -m voiceassist --help"""

import json
import logging
import shutil
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer

from voiceassist import __version__
from voiceassist.actions.display import Shown, as_text
from voiceassist.actions.files import FILES, OTHER, TO_EDIT, NumberedFile, is_url
from voiceassist.backup import (
    BEFORE,
    BackupError,
    read_backup,
    restore_backup,
    save_backup,
    suggested_place,
)
from voiceassist.core.commands import CommandError
from voiceassist.core.rights import EVERYTHING, RIGHTS
from voiceassist.core.settings import SETTINGS, SettingError, get_setting
from voiceassist.model_list import LANGUAGE, MODELS, as_size, find_model
from voiceassist.models import ModelError, bytes_left, download_models, missing_models
from voiceassist.outside import apply_outside
from voiceassist.paths import data_dir, database_path, models_dir
from voiceassist.profiles import Profile, Profiles
from voiceassist.runtime import (
    missing_for_start,
    open_database,
    own_commands,
    parts_for_start,
    parts_in_use,
    remove_model,
    use_model,
)
from voiceassist.storage.database import Database, check_voice_name
from voiceassist.storage.shelf import Entry, Shelf

app = typer.Typer(
    help="Offline voice assistant for this computer. Without a command, it opens the window.",
    no_args_is_help=False,
    context_settings={"help_option_names": ["-h", "--help"]},
    pretty_exceptions_enable=False,
)
file_app = typer.Typer(help="Files that open by their number.", no_args_is_help=True)
config_app = typer.Typer(help="See and change preferences.", no_args_is_help=True)
voice_app = typer.Typer(help="Voices that Voice Recognition obeys.", no_args_is_help=True)
action_app = typer.Typer(
    help="Find and allow what it can do besides your own commands.", no_args_is_help=True
)
model_app = typer.Typer(help="Models: download, choose and delete them.", no_args_is_help=True)
profile_app = typer.Typer(help="All settings under a name, such as “exam”.", no_args_is_help=True)
backup_app = typer.Typer(help="One file with everything that you made.", no_args_is_help=True)
app.add_typer(file_app, name="file")
app.add_typer(config_app, name="config")
app.add_typer(voice_app, name="voice")
app.add_typer(action_app, name="action")
app.add_typer(model_app, name="model")
app.add_typer(profile_app, name="profile")
app.add_typer(backup_app, name="backup")

_EXTRAS = "recognition", "gpu", "language", "replies"

JsonOption = Annotated[bool, typer.Option("--json", help="Print JSON for use in scripts.")]


@contextmanager
def _database() -> Iterator[Database]:
    database = open_database()
    try:
        yield database
    finally:
        database.close()


def _version(value: bool) -> None:
    if value:
        typer.echo(f"voiceassist {__version__}")
        raise typer.Exit


@app.callback(invoke_without_command=True)
def _root(
    context: typer.Context,
    _show_version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show version.")
    ] = False,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show details.")] = False,
) -> None:
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING)
    if context.invoked_subcommand is None:
        gui()


@app.command()
def gui(
    background: Annotated[
        bool,
        typer.Option("--background", help="Only an icon next to the clock. It waits for its name."),
    ] = False,
) -> None:
    """Open the window."""
    from voiceassist.ui.app import run_gui

    raise typer.Exit(run_gui(background))


@app.command()
def run(
    mode: Annotated[
        str | None, typer.Option(help="name or always. Overrides the saved setting once.")
    ] = None,
    mute: Annotated[bool, typer.Option("--mute", help="Do not speak replies.")] = False,
) -> None:
    """Listen to the microphone and carry out commands. Press Ctrl+C to stop."""
    from voiceassist.core.assistant import Assistant, Heard, Notice, Outcome, Problem, State
    from voiceassist.runtime import keep_listening

    def wanted_mode() -> str:
        wanted = get_setting("assistant.mode").parse(mode or database.get("assistant.mode"))
        if wanted == "button":
            raise SettingError("The Talk button is only in the window. Use --mode name or always.")
        return wanted

    def begin(assistant: Assistant) -> bool:
        assistant.mode = wanted_mode()
        needs_name = assistant.mode == "name" and database.get("recognition.mode") != "voice"
        name = database.get("assistant.name")
        hint = f"Say “{name}, next slide”." if needs_name else "Say a command."
        typer.echo(f"Listening. {hint} Press Ctrl+C to stop.")
        return True

    def show(event: object) -> None:
        if isinstance(event, Heard) and event.addressed:
            typer.echo(f"You:  {event.text}")
        elif isinstance(event, Outcome):
            name = database.get("assistant.name")
            typer.echo(f"{name}:  {event.message or 'Done.'}  [{event.kind}]")
        elif isinstance(event, Problem | Notice) and event.message:
            typer.echo(event.message, err=True)
        elif isinstance(event, Shown) and (text := as_text(event)):
            typer.echo(text)
        elif event is State.ASLEEP:
            typer.echo(f"Asleep. Say “{database.get('assistant.name')}” to wake me.")
        elif event is State.STOPPED:
            typer.echo("Stopped listening.")

    with _database() as database:
        wanted_mode()
        typer.echo("Loading…")
        keep_listening(database, show, begin, lambda: typer.echo("Loading…"), speak=not mute)


@app.command()
def test(
    text: Annotated[str, typer.Argument(help="What you would say, in quotes.")],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", "-n", help="Only show the match. Do nothing.")
    ] = False,
    speak: Annotated[bool, typer.Option("--speak", help="Speak the reply as well.")] = False,
    as_json: JsonOption = False,
) -> None:
    """Type a command to see what it matches, then carry it out."""
    from voiceassist.core.assistant import Notice
    from voiceassist.runtime import build_assistant

    def show(event: object) -> None:
        if isinstance(event, Notice):
            typer.echo(event.message, err=True)
        elif isinstance(event, Shown) and (shown := as_text(event)):
            typer.echo(shown, err=True)

    with (
        _database() as database,
        build_assistant(database, show, listen=False, speak=speak) as assistant,
    ):
        if database.get("language.enabled") or (database.get("replies.enabled") and not dry_run):
            typer.echo("Loading the AI model…", err=True)
            assistant.wait_for_language()
        match = assistant.match(text)
        action = match.command.action if match.command else ""
        result = {
            "decision": match.decision.value,
            "score": round(match.score, 3),
            "phrase": match.phrase,
            "action": action,
            "target": match.command.target if match.command else "",
            "runner_up": match.runner_up,
            "runner_up_score": round(match.runner_up_score, 3),
        }
        outcome = None
        if not dry_run:
            outcome = assistant.handle(text, addressed=True, how="typed")
            result["outcome"] = outcome.kind if outcome else "nothing"
            result["message"] = outcome.message if outcome else ""
        if as_json:
            typer.echo(json.dumps(result, ensure_ascii=False))
        else:
            does = f"{action} {result['target']}".strip()
            typer.echo(f"Best match: {match.phrase or '(none)'}  {match.score:.0%}  {does}")
            typer.echo(f"Runner-up:  {match.runner_up or '(none)'}  {match.runner_up_score:.0%}")
            typer.echo(f"Decision:   {match.decision.value}")
            if outcome:
                typer.echo(f"Result:     {outcome.kind}. {outcome.message}")
        if outcome and outcome.kind == "failed":
            raise typer.Exit(1)


@app.command()
def say(text: Annotated[str, typer.Argument(help="What to say, in quotes.")]) -> None:
    """Hear the assistant's voice."""
    from voiceassist.runtime import load_speaker

    _require_models()
    with _database() as database:
        speed, volume = database.get("voice.speed"), database.get("voice.volume")
        try:
            load_speaker(database).say(text, speed, volume)
        except ConnectionError as error:
            raise SettingError(f"{error}. See: voiceassist devices") from None


@app.command()
def setup(
    extra: Annotated[
        str, typer.Argument(help=f"An optional part instead: {', '.join(_EXTRAS)}.")
    ] = "",
) -> None:
    """Download the voice models (about 650 MB, only once)."""
    if extra and extra not in _EXTRAS:
        raise ModelError(f"Unknown part “{extra}”. Use one of: {', '.join(_EXTRAS)}")
    with _database() as database:
        parts = parts_for_start(database)
        if extra:
            parts = [database.get(f"{extra}.model") if extra in (LANGUAGE, "replies") else extra]
    _download(*parts)


def _download(*parts: str) -> None:
    if not missing_models(models_dir(), *parts):
        typer.echo("All models are already here.")
        return
    left = bytes_left(models_dir(), *parts)
    with typer.progressbar(length=left, label="Downloading") as bar:
        last: dict[str, int] = {}

        def progress(path: str, done: int, _total: int) -> None:
            # The first news about a file includes what an earlier try left here.
            bar.update(done - last[path] if path in last else 0)
            last[path] = done

        download_models(models_dir(), *parts, progress=progress)
    typer.echo("Done. Everything now works offline.")


@app.command()
def doctor() -> None:
    """Check that everything the assistant needs is working."""
    failed = False
    for name, check in _CHECKS:
        try:
            ok, detail = True, check()
        except Exception as error:  # Report every problem, not just the first.
            ok, detail = False, str(error)
        failed |= not ok
        typer.secho(f"{'ok  ' if ok else 'FAIL'}  {name}: {detail}", fg="green" if ok else "red")
    if failed:
        raise typer.Exit(1)


def _require_models() -> None:
    with _database() as database:
        missing = missing_for_start(database)
    if missing:
        raise ModelError(f"{len(missing)} model files are missing. Run: voiceassist setup")


def _check_models() -> str:
    _require_models()
    return str(models_dir())


def _check_microphone() -> str:
    from voiceassist.audio.devices import microphone_choices

    return _check_device(microphone_choices(), "audio.microphone")


def _check_speakers() -> str:
    from voiceassist.audio.outputs import speaker_choices

    return _check_device(speaker_choices(), "audio.speaker")


def _check_device(choices: list, setting: str) -> str:
    with _database() as database:
        key = database.get(setting)
    if len(choices) < 2:  # The first one is only "System default".
        raise RuntimeError("none found")
    for choice in choices:
        if choice.key == key:
            if choice.is_here:
                return choice.name
            raise RuntimeError(f"{choice.name} isn't connected")
    raise RuntimeError("the chosen one was not found. Choose another in Settings")


def _check_libreoffice() -> str:
    from voiceassist.actions.impress import load_uno

    if not (path := shutil.which("soffice")):
        raise RuntimeError("not installed. Run: sudo apt install libreoffice-impress")
    load_uno()
    return path


def _check_window() -> str:
    import ctypes.util

    if sys.platform == "linux" and not ctypes.util.find_library("xcb-cursor"):
        raise RuntimeError("missing library. Run: sudo apt install libxcb-cursor0")
    return "Qt libraries found"


def _check_recognition() -> str:
    from voiceassist.runtime import load_voice_check, require_recognition_model

    with _database() as database:
        if database.get("recognition.mode") != "voice":
            return "off, any voice can give commands"
        require_recognition_model()
        load_voice_check(database).require_a_voice()
        return f"on, obeys {', '.join(v.name for v in database.voices() if v.enabled)}"


def _check_gpu() -> str:
    from voiceassist.audio.gpu import graphics_card, load_library

    with _database() as database:
        if database.get("compute.device") != "hardware":
            return "off, speech is understood by the processor"
    load_library()
    import ctranslate2

    if not ctranslate2.get_cuda_device_count():
        raise RuntimeError(f"{graphics_card()} is there, but its driver doesn't respond")
    return f"on, {graphics_card()}"


def _check_language(purpose: str = "language") -> str:
    from voiceassist.runtime import load_language_model

    with _database() as database:
        if not database.get(f"{purpose}.enabled"):
            return "off, only the phrases count" if purpose == "language" else "off, usual replies"
        problems: list[str] = []
        model = load_language_model(database, problems.append, purpose)
    if model is None:
        raise RuntimeError(problems[0])
    return f"on, uses {model.where_it_runs()}"


def _check_actions() -> str:
    from voiceassist.actions.library import Library

    with _database() as database:
        library = Library(database)
    ready = sum(library.is_on(item) for item in library.items)
    return f"{len(library.items)} besides your own commands, {ready} switched on"


def _check_commands() -> str:
    count = len(own_commands())
    return f"{count} of your own" if count else "none of your own yet"


def _check_files() -> str:
    with _database() as database:
        entries = Shelf(database, FILES, NumberedFile).all()
    if missing := [str(entry.number) for entry in entries if not entry.value.is_there]:
        raise RuntimeError(f"not found any more: file {', '.join(missing)}")
    return f"{len(entries)} with a number" if entries else "none yet"


_CHECKS = (
    ("Models", _check_models),
    ("Microphone", _check_microphone),
    ("Speakers", _check_speakers),
    ("LibreOffice", _check_libreoffice),
    ("Window", _check_window),
    ("Voice recognition", _check_recognition),
    ("GPU acceleration", _check_gpu),
    ("Free wording", _check_language),
    ("Qwen replies", lambda: _check_language("replies")),
    ("Actions", _check_actions),
    ("Commands", _check_commands),
    ("Files", _check_files),
)


@app.command()
def devices() -> None:
    """List microphones and speakers. Use the second line with: config set audio.microphone "..."
    or audio.speaker."""
    from voiceassist.audio.devices import microphone_choices
    from voiceassist.audio.outputs import speaker_choices

    for title, choices in (("Microphones", microphone_choices()), ("Speakers", speaker_choices())):
        typer.echo(f"{title}:")
        for choice in choices:
            typer.echo(f"{choice.name}{'' if choice.is_here else ', not connected'}")
            typer.echo(f"    {choice.key}")


@app.command()
def history(
    limit: Annotated[int, typer.Option("--limit", "-n", min=1, max=1000)] = 20,
    clear: Annotated[bool, typer.Option("--clear", help="Delete the history.")] = False,
    export: Annotated[
        Path | None,
        typer.Option(help="Save everything to a .csv, .txt or .json file.", dir_okay=False),
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Show recent commands, or save all of them with every detail."""
    from voiceassist.storage.log import write_log

    with _database() as database:
        if clear:
            database.clear_history()
            typer.echo("History deleted.")
            return
        if export:
            try:
                typer.echo(write_log(export, database.history(-1)))
            except OSError as error:
                raise SettingError(f"Not saved: {error.strerror or error}") from None
            return
        entries = database.history(limit)
        if as_json:
            typer.echo(json.dumps([vars(e) for e in entries], ensure_ascii=False))
        elif not entries:
            typer.echo("No commands yet.")
        else:
            for e in entries:
                typer.echo(f"{e.at}  {e.outcome:9}  {e.score:4.0%}  “{e.heard}” → {e.phrase}")


@file_app.command("list")
def file_list(as_json: JsonOption = False) -> None:
    """Show the numbers, and which files they stand for."""
    with _database() as database:
        entries = Shelf(database, FILES, NumberedFile).all()
    if as_json:
        rows = [{"number": e.number, "kind": e.value.kind, **vars(e.value)} for e in entries]
        typer.echo(json.dumps(rows, ensure_ascii=False))
        return
    for entry in entries:
        missing = "" if entry.value.is_there else "  (not found)"
        typer.echo(f"{entry.number}. {entry.value.kind}: {entry.value.place}{missing}")
    if not entries:
        typer.echo("No files yet. Add one with: file add PATH")


@file_app.command("add")
def file_add(
    place: Annotated[str, typer.Argument(help="A file, a folder or a web address.")],
    opens: Annotated[
        str,
        typer.Option("--with", help=f"The id of an app, or “{TO_EDIT}” to edit a presentation."),
    ] = "",
) -> None:
    """Give a file, a folder or a website the next free number."""
    from voiceassist.actions.apps import installed_apps

    file = NumberedFile(place if is_url(place) else str(Path(place).expanduser().resolve()), opens)
    if not file.is_there:
        raise SettingError(f"“{place}” was not found")
    if opens not in ("", TO_EDIT, *installed_apps()):
        raise SettingError(f"Unknown app “{opens}”. Find its id with: action list WORDS")
    if file.kind == OTHER and not opens:
        raise SettingError("This kind of file needs an app. Add for example: --with code")
    with _database() as database:
        number = Shelf(database, FILES, NumberedFile).add(file)
    typer.echo(f"This is file {number} now. Say: open file number {number}")


@file_app.command("remove")
def file_remove(number: int) -> None:
    """Take a file off the list. The file itself stays."""
    with _database() as database:
        if not Shelf(database, FILES, NumberedFile).remove(number):
            raise SettingError(f"There is no file {number}")
    typer.echo(f"File {number} is off the list.")


@voice_app.command("list")
def voice_list() -> None:
    """Show the saved voices. The ones that may give commands are marked with *."""
    with _database() as database:
        voices = database.voices()
    for voice in voices:
        rights = "" if voice.rights == EVERYTHING else f"  ({RIGHTS[voice.rights]})"
        typer.echo(f"{'*' if voice.enabled else ' '} {voice.name}{rights}")
    if not voices:
        typer.echo("No saved voices yet. Add yours with: voice add NAME")


@voice_app.command("add")
def voice_add(name: str) -> None:
    """Save a voice by reading a few sentences aloud. Only numbers are kept, no recording."""
    from voiceassist.audio.enroll import SENTENCES, Enrollment
    from voiceassist.runtime import load_voiceprinter, require_recognition_model

    name = check_voice_name(name)
    require_recognition_model()
    enrollment = Enrollment(load_voiceprinter())
    with _database() as database:
        typer.echo(f"Read {len(SENTENCES)} sentences aloud, the way you normally speak.")
        for sentence in _hear_sentences(database, lambda: _show_sentence(enrollment)):
            typer.echo(f"    {enrollment.add(sentence) or 'Good.'}")
            if enrollment.is_complete:
                database.save_voice(enrollment.result(name))
                typer.echo(f"Saved {name}. Check it with: voice test")
                return
            _show_sentence(enrollment)


def _show_sentence(enrollment) -> None:
    typer.echo(f"{enrollment.accepted + 1}. {enrollment.sentence}")


@voice_app.command("test")
def voice_test() -> None:
    """Show who it hears, without carrying anything out. Press Ctrl+C to stop."""
    from voiceassist.runtime import load_voice_check, require_recognition_model

    require_recognition_model()
    with _database() as database:
        check = load_voice_check(database)
        check.require_a_voice()
        start = "Say anything, for example “next slide please”. Press Ctrl+C to stop."
        for sentence in _hear_sentences(database, lambda: typer.echo(start)):
            typer.echo(str(check(sentence)))


def _hear_sentences(database: Database, on_ready: Callable[[], None]) -> Iterator:
    """Yield what is said until the caller has had enough."""
    from voiceassist.audio.enroll import PAUSE_MS, spoken_sentences
    from voiceassist.audio.recorder import SentenceSplitter, SpeechDetector
    from voiceassist.runtime import MicrophoneError, open_microphone

    splitter = SentenceSplitter(SpeechDetector(), PAUSE_MS)
    with open_microphone(database) as microphone:
        on_ready()
        yield from spoken_sentences(microphone, splitter, lambda: False)
    raise MicrophoneError("The microphone was disconnected.")


@voice_app.command("on")
def voice_on(name: str) -> None:
    """Let a saved voice give commands."""
    with _database() as database:
        database.enable_voice(name, True)
    typer.echo(f"{name} can give commands.")


@voice_app.command("off")
def voice_off(name: str) -> None:
    """Keep a saved voice, but ignore it."""
    with _database() as database:
        database.enable_voice(name, False)
    typer.echo(f"{name} is ignored now.")


@voice_app.command("rights")
def voice_rights(
    name: str,
    rights: Annotated[str, typer.Argument(help=f"One of: {', '.join(RIGHTS)}.")],
) -> None:
    """Decide what a saved voice may do, while Voice Recognition is on."""
    with _database() as database:
        database.set_rights(name, rights)
    typer.echo(f"{name} may do: {RIGHTS[rights]}.")


@voice_app.command("delete")
def voice_delete(name: str) -> None:
    """Delete a saved voice."""
    with _database() as database:
        database.delete_voice(name)
    typer.echo(f"Deleted the voice “{name}”.")


@action_app.command("list")
def action_list(
    search: Annotated[
        list[str] | None, typer.Argument(help="Only those with these words, such as: heart")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Show what it can do and what to say. The ones that are switched on are marked with *."""
    from voiceassist.actions.library import Library

    with _database() as database:
        library = Library(database)
    found = [(item, library.is_on(item)) for item in library.search(" ".join(search or []))]
    if as_json:
        rows = [
            {"key": i.key, "group": i.group, "does": i.title, "say": i.say, "on": on}
            for i, on in found
        ]
        typer.echo(json.dumps(rows, ensure_ascii=False))
        return
    for item, on in found:
        typer.echo(f"{'*' if on else ' '} {item.title}: “{'” or “'.join(item.say[:3])}”")
        typer.echo(f"    {item.key}")
    count = "1 action." if len(found) == 1 else f"{len(found)} actions."
    typer.echo(count if found else "Nothing found. Try another word.")


@action_app.command("on")
def action_on(key: Annotated[list[str], typer.Argument(help="Such as: app.open firefox")]) -> None:
    """Allow an app, or let an action work without the name while Voice Recognition is on."""
    title = _switch_action(" ".join(key), True)
    typer.echo(f"Switched on: {title}.")


@action_app.command("off")
def action_off(key: Annotated[list[str], typer.Argument(help="Such as: sound.up")]) -> None:
    """Never open an app, or let an action work only after the name."""
    title = _switch_action(" ".join(key), False)
    typer.echo(f"Switched off: {title}.")


def _switch_action(key: str, on: bool) -> str:
    from voiceassist.actions.library import Library

    with _database() as database:
        library = Library(database)
        item = library.find(key)
        if item is None:
            raise SettingError(f"Unknown action “{key}”. Find it with: action list WORDS")
        library.switch(item, on)
    return item.title


@model_app.command("list")
def model_list(as_json: JsonOption = False) -> None:
    """Show all models. The ones in use are marked with *."""
    with _database() as database:
        used = parts_in_use(database)
    rows = [
        {
            "key": model.key,
            "for": model.job,
            "name": model.name,
            "about": model.about,
            "size": model.size,
            "here": not missing_models(models_dir(), model.key),
            "used": model.key in used,
        }
        for model in MODELS
    ]
    if as_json:
        typer.echo(json.dumps(rows, ensure_ascii=False))
        return
    for row in rows:
        here = "" if row["here"] else ", not downloaded"
        typer.echo(f"{'*' if row['used'] else ' '} {row['key']} ({as_size(row['size'])}{here})")
        typer.echo(f"    {row['name']}. {row['about']}")


@model_app.command("get")
def model_get(key: str) -> None:
    """Download a model."""
    _download(_known_model(key))


@model_app.command("use")
def model_use(key: str) -> None:
    """Choose a model for its job, from the next start on."""
    with _database() as database:
        use_model(database, _known_model(key))
    typer.echo(f"{find_model(key).name} is used from the next start on.")


@model_app.command("delete")
def model_delete(key: str) -> None:
    """Delete a model that is not in use, to free its space."""
    with _database() as database:
        remove_model(database, _known_model(key))
    typer.echo(f"Deleted {find_model(key).name}.")


def _known_model(key: str) -> str:
    if find_model(key) is None:
        raise ModelError(f"Unknown model “{key}”. See: model list")
    return key


@profile_app.command("list")
def profile_list() -> None:
    """Show the saved profiles. The one in use is marked with *."""
    with _database() as database:
        profiles = Profiles(database)
        for entry in profiles.all():
            mark = "*" if profiles.is_in_use(entry.value) else " "
            typer.echo(f"{mark} {entry.value.name}")


@profile_app.command("save")
def profile_save(name: str) -> None:
    """Save all settings under a name, also in place of an older profile."""
    with _database() as database:
        typer.echo(f"Saved as “{Profiles(database).save(name)}”.")


@profile_app.command("use")
def profile_use(name: str) -> None:
    """Change all settings to those of a profile."""
    with _database() as database:
        number = _known_profile(database, name).number
        typer.echo(Profiles(database).use(number).report(is_running=False))


@profile_app.command("delete")
def profile_delete(name: str) -> None:
    """Delete a profile. The settings stay as they are."""
    with _database() as database:
        entry = _known_profile(database, name)
        Profiles(database).remove(entry.number)
    typer.echo(f"Deleted the profile “{entry.value.name}”.")


def _known_profile(database: Database, name: str) -> Entry[Profile]:
    if entry := Profiles(database).find(name):
        return entry
    raise SettingError(f"No profile is named “{name}”. See: profile list")


@backup_app.command("save")
def backup_save(
    file: Annotated[
        Path | None, typer.Argument(help="A file or a folder. Without it: Documents.")
    ] = None,
) -> None:
    """Save commands, lists, class records, voices, profiles and settings. Logins are not in it."""
    path = (file or suggested_place()).expanduser()
    if path.is_dir():
        path /= suggested_place().name
    with _database() as database:
        save_backup(database, path)
    typer.echo(f"Saved: {path}")


@backup_app.command("restore")
def backup_restore(file: Path) -> None:
    """Put a backup in place of what is here. Close the window first."""
    from voiceassist.ui.only_one import call

    backup = read_backup(file.expanduser())
    if call(str(database_path())):
        raise BackupError("Close the window first, because it uses what I would replace.")
    with _database() as database:
        problems = restore_backup(database, backup)
    typer.echo(f"Restored the backup from {backup.saved:%B %-d, %Y, %-I:%M %p}.")
    typer.echo(f"What was here before: {data_dir() / BEFORE}")
    for problem in problems:
        typer.echo(problem)


@config_app.command("list")
def config_list(as_json: JsonOption = False) -> None:
    """Show every preference and its value."""
    with _database() as database:
        values = database.all_settings()
    if as_json:
        typer.echo(json.dumps(values, ensure_ascii=False))
        return
    for setting in SETTINGS:
        changed = " (changed)" if values[setting.key] != setting.default else ""
        typer.echo(f"{setting.key} = {values[setting.key]}{changed}")


@config_app.command("get")
def config_get(key: str) -> None:
    """Show one preference."""
    with _database() as database:
        typer.echo(database.get(key))


@config_app.command("set")
def config_set(key: str, value: str) -> None:
    """Change a preference."""
    with _database() as database:
        typer.echo(f"{key} = {database.set(key, value)}")
        apply_outside(database)


@config_app.command("reset")
def config_reset(key: str) -> None:
    """Return a preference to its default."""
    with _database() as database:
        database.reset(key)
        typer.echo(f"{key} = {database.get(key)}")
        apply_outside(database)


def main() -> None:
    """Run the CLI, showing expected problems as one clear line instead of a traceback."""
    from voiceassist.actions.impress import ImpressError
    from voiceassist.runtime import MicrophoneError

    data_dir().mkdir(parents=True, exist_ok=True)
    try:
        app()
    except (
        *(CommandError, SettingError, ModelError, MicrophoneError, ImpressError, BackupError),
    ) as error:
        typer.secho(f"Error: {error}", fg="red", err=True)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
