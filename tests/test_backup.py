"""One file with everything that the user made: saving it, checking it, and restoring it."""

import importlib
import json
import re
import threading
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from voiceassist import backup, runtime
from voiceassist.actions.apps import OWN_APPS, OwnApp
from voiceassist.actions.classroom import CLASSES, TEAMS, ClassList, Team
from voiceassist.actions.files import FILES, NumberedFile
from voiceassist.actions.finder import FOUND
from voiceassist.actions.keyboard import TEXTS, SavedText
from voiceassist.actions.learning import SETTLED, WORDINGS, Settled, Wording
from voiceassist.actions.logins import LOGINS, Login
from voiceassist.actions.notes import NOTES, Note
from voiceassist.actions.records import ATTENDANCE, SCORES, Attendance, ScoreSheet
from voiceassist.actions.reminders import REMINDERS, Reminder
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.actions.tidy import TIDIED
from voiceassist.actions.timetable import TIMETABLE, Lesson
from voiceassist.backup import (
    BEFORE,
    LISTS,
    BackupError,
    read_backup,
    restore_backup,
    save_backup,
)
from voiceassist.core.commands import Command, load_commands, save_commands
from voiceassist.core.rights import SLIDES
from voiceassist.paths import PROJECT_ROOT
from voiceassist.profiles import PROFILES, Profile
from voiceassist.storage.database import Database, SavedVoice
from voiceassist.storage.shelf import Entry, Shelf
from voiceassist.ui import backup as panel_module
from voiceassist.ui import listening
from voiceassist.ui.app import MainWindow
from voiceassist.ui.only_one import OnlyOne
from voiceassist.ui.orb import Mood

NOW = datetime.now().replace(microsecond=0)
# One of everything that a teacher can have.
THINGS = {
    FILES: NumberedFile("/home/teacher/lesson 1.pptx", "edit"),
    OWN_APPS: OwnApp("grade book", "calc", "/home/teacher/grades.ods"),
    ROUTINES: Routine("Start class", ["open file 1", "take attendance"]),
    PROFILES: Profile("Exam", {"timer.warning": 5}),
    REMINDERS: Reminder("call the parents", (NOW + timedelta(days=2)).isoformat()),
    NOTES: Note("buy chalk", is_done=True),
    CLASSES: ClassList("7B", ["Ben Cruz", "Ella Santos"], ["Ben Cruz"]),
    TIMETABLE: Lesson("7B", "024", "08:00", "09:00", "Science", "Start class"),
    ATTENDANCE: Attendance("7B", "2026-12-21", ["Ben Cruz", "Ella Santos"], ["Ben Cruz"]),
    SCORES: ScoreSheet("7B", "Quiz 3", "2026-12-21", 20, {"Ella Santos": 18.5}),
    TEAMS: Team("Lions", 7),
    TEXTS: SavedText("address", "12 Mabini Street"),
    WORDINGS: Wording("lights out", "turn off the screen", 3),
    SETTLED: Settled(["open file 1", "take attendance"]),
}
COMMANDS = [Command(["good morning ana"], "assistant.say", reply="Good morning, class.")]
VOICE = SavedVoice("Jonah", "test", bytes(range(256)), enabled=False, rights=SLIDES)
SETTINGS = {"assistant.name": "Bea", "voice.beeps": True, "audio.pause_ms": 900}


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    """What would be changed on the real desktop."""
    for module in ("profiles", "ui.settings"):
        monkeypatch.setattr(f"voiceassist.{module}.apply_outside", lambda _: None)


def fill(database):
    """Everything that a backup must bring back."""
    for kind, thing in THINGS.items():
        Shelf(database, kind, type(thing)).put(3, thing)
    save_commands(backup.commands_path(), COMMANDS)
    database.switch_action("computer.run file close {number}", True)
    database.save_voice(VOICE)
    database.set_many(SETTINGS)


def contents(database):
    """What is in a backup, as it is on this computer."""
    return {
        "lists": {kind: Shelf(database, kind, type_).all() for kind, type_ in LISTS.items()},
        "commands": load_commands(backup.commands_path()),
        "actions": database.switched_actions(),
        "voices": database.voices(),
        "settings": backup.present_settings(database),
    }


@pytest.fixture
def saved(database, tmp_path):
    """The path of a backup with one of everything."""
    fill(database)
    path = tmp_path / "saved.json"
    save_backup(database, path)
    return path


@pytest.fixture
def new_computer(tmp_path, monkeypatch):
    """Another folder for the data, with nothing in it."""
    folder = tmp_path / "another computer"
    monkeypatch.setenv("VOICEASSIST_DATA", str(folder))
    database = Database(folder / "voiceassist.db")
    yield database
    database.close()


def rewrite(path, checksum=True, **changes):
    """Change what is in a backup. With `checksum`, as if the app had written it that way."""
    data = {**json.loads(path.read_text(encoding="utf-8")), **changes}
    if checksum:
        data["checksum"] = backup._checksum(data)
    path.write_text(json.dumps(data), encoding="utf-8")


# --- Saving and restoring -------------------------------------------------------------------


def test_everything_comes_back_in_an_empty_folder(saved, new_computer):
    empty = contents(new_computer)
    assert restore_backup(new_computer, read_backup(saved)) == []
    assert contents(new_computer) == {
        "lists": {kind: [Entry(3, THINGS[kind])] for kind in LISTS},
        "commands": COMMANDS,
        "actions": {"computer.run file close {number}": True},
        "voices": [VOICE],
        "settings": {**empty["settings"], **SETTINGS},
    }


def test_no_logins_and_no_history_are_in_it(database, tmp_path):
    fill(database)
    Shelf(database, LOGINS, Login).add(Login("School portal", "teacher@example.org", "key-1"))
    database.add_history("open my secret file", "open file 1", 0.9, "done")
    database.set("class.current", 3)
    save_backup(database, tmp_path / "saved.json")
    text = (tmp_path / "saved.json").read_text(encoding="utf-8")
    for private in ("School portal", "teacher@example.org", "key-1", "secret", "class.current"):
        assert private not in text
    assert "Ella Santos" in text  # So the window says that it has to be kept safe,
    assert (tmp_path / "saved.json").stat().st_mode & 0o777 == 0o600  # and nobody else can read it.


def test_every_list_is_in_it_or_is_left_out_on_purpose():
    """If this fails, there is a new list: add it to LISTS, or to these three."""
    source, used = PROJECT_ROOT / "src", set()
    for path in source.rglob("*.py"):
        module = ".".join(path.relative_to(source).with_suffix("").parts)
        for name in re.findall(r"Shelf\([\w.]+, ([A-Z]\w+), \w+\)", path.read_text("utf-8")):
            used.add(getattr(importlib.import_module(module), name))
    assert used == {*LISTS, LOGINS, FOUND, TIDIED}
    assert THINGS.keys() == LISTS.keys()


def test_what_is_not_in_it_stays(database, saved):
    login = Login("School portal", "teacher", "key-1")
    Shelf(database, LOGINS, Login).add(login)
    database.add_history("next", "next slide", 0.9, "done")
    database.set_many({"learning.since": "2026-12-01", "window.circle": "10,20"})
    restore_backup(database, read_backup(saved))
    assert Shelf(database, LOGINS, Login).get(1) == login and len(database.history()) == 1
    assert database.get("learning.since") == "2026-12-01"
    assert database.get("window.circle") == "10,20"


def test_what_was_here_is_saved_first(database, saved, data):
    """So a wrong backup can be undone, as often as one likes."""
    old = contents(database)
    for kind in LISTS:
        database.clear_entries(kind)
    Shelf(database, NOTES, Note).add(Note("a new note"))
    save_commands(backup.commands_path(), [])
    database.delete_voice("jonah")
    database.set("assistant.name", "Cara")
    new = contents(database)
    restore_backup(database, read_backup(saved))
    assert contents(database) == old
    for expected in (new, old):
        restore_backup(database, read_backup(data / BEFORE))
        assert contents(database) == expected


def test_reminders_that_are_over_do_not_come_back(database, new_computer, tmp_path):
    shelf, past = Shelf(database, REMINDERS, Reminder), (NOW - timedelta(days=9)).isoformat()
    later = Reminder("later", (NOW + timedelta(hours=1)).isoformat())
    every_week = Reminder("staff meeting", past, "weekly 0")
    for reminder in (Reminder("over", past), later, every_week):
        shelf.add(reminder)
    save_backup(database, tmp_path / "saved.json")
    restore_backup(new_computer, read_backup(tmp_path / "saved.json"))
    entries = Shelf(new_computer, REMINDERS, Reminder).all()
    assert [(e.number, e.value) for e in entries] == [(2, later), (3, every_week)]


def test_no_other_class_is_chosen_by_its_number(database, saved):
    database.set_many({"class.current": 1, "class.chosen_at": NOW.isoformat()})
    restore_backup(database, read_backup(saved))
    assert database.get("class.current") == 0 and database.get("class.chosen_at") == ""


# --- What can be wrong ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "not a backup"),
        ("PK\x03\x04", "not a backup"),
        ("[1, 2]", "not a backup"),
        ('{"commands": []}', "not a backup"),
        ("[" * 100_000, "not a backup"),
        ('{"what": "Voice Assistant backup"}', "damaged or changed"),
    ],
)
def test_other_files(tmp_path, text, problem):
    (tmp_path / "other.json").write_text(text, encoding="utf-8")
    with pytest.raises(BackupError, match=problem):
        read_backup(tmp_path / "other.json")


def test_files_that_cannot_be_read(tmp_path, monkeypatch, saved):
    for path, problem in ((tmp_path / "gone.json", "No such file"), (tmp_path, "directory")):
        with pytest.raises(BackupError, match=f"I can't read this file: .*{problem}"):
            read_backup(path)
    monkeypatch.setattr(backup, "_MOST_BYTES", 1000)
    with pytest.raises(BackupError, match="not a backup"):
        read_backup(saved)


def test_a_file_that_was_changed_is_not_used(saved):
    lists = json.loads(saved.read_text(encoding="utf-8"))["lists"]
    lists[OWN_APPS][0][1]["program"] = "/home/somebody/bad"
    rewrite(saved, checksum=False, lists=lists)
    with pytest.raises(BackupError, match="damaged or changed"):
        read_backup(saved)


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"version": 2}, "from a newer version of this app"),
        ({"version": "x"}, "doesn't fit"),
        ({"saved": "yesterday"}, "doesn't fit"),
        ({"settings": [1]}, "doesn't fit"),
        ({"actions": None}, "doesn't fit"),
        ({"commands": [{"phrases": ["hello"], "action": "computer.explode"}]}, "doesn't fit"),
        ({"lists": {NOTES: [[1, {"colour": "red"}]]}}, "doesn't fit"),
        ({"lists": {NOTES: "x"}}, "doesn't fit"),
        ({"voices": [{"name": "Jonah"}]}, "doesn't fit"),
        ({"voices": [{"name": "Jonah", "model": "m", "print": "?"}]}, "doesn't fit"),
    ],
)
def test_contents_of_another_version(saved, changes, problem):
    rewrite(saved, **changes)
    with pytest.raises(BackupError, match=problem):
        read_backup(saved)


def test_a_missing_part_is_explained(saved):
    data = json.loads(saved.read_text(encoding="utf-8"))
    del data["version"], data["checksum"]
    saved.write_text(json.dumps({**data, "checksum": backup._checksum(data)}), encoding="utf-8")
    with pytest.raises(BackupError, match="doesn't fit"):
        read_backup(saved)


def test_nothing_changes_if_a_part_of_it_fails(database, saved, monkeypatch):
    Shelf(database, NOTES, Note).add(Note("a new note"))
    before = contents(database)

    def fail(*_, **__):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backup, "save_commands", fail)
    with pytest.raises(BackupError, match=r"I restored nothing: .*No space left"):
        restore_backup(database, read_backup(saved))
    assert contents(database) == before
    monkeypatch.setattr(backup, "write_whole", fail)  # It can't even save what is here.
    with pytest.raises(BackupError, match="couldn't save the backup: No space left"):
        restore_backup(database, read_backup(saved))
    assert contents(database) == before


def test_a_mistake_in_the_own_commands(database, saved, data):
    """They can't be saved, but a backup from before repairs them."""
    broken = '{"commands": [oops]}'
    (data / "commands.json").write_text(broken, encoding="utf-8")
    with pytest.raises(BackupError, match=r"I saved nothing\. Your own commands have a mistake"):
        save_backup(database, data / "new.json")
    assert not (data / "new.json").exists()
    (problem,) = restore_backup(database, read_backup(saved))
    assert "“commands.broken”" in problem
    assert (data / "commands.broken").read_text(encoding="utf-8") == broken
    assert load_commands(data / "commands.json") == COMMANDS


def test_what_this_computer_does_not_have(database, new_computer, tmp_path, monkeypatch):
    database.save_voice(VOICE)  # which is switched off
    database.save_voice(replace(VOICE, name="Clent", enabled=True))
    models = {"whisper.model": "whisper-large-v3-turbo", "voice.model": "my-voice"}
    database.set_many({"recognition.mode": "voice", "timer.warning": 4, **models})
    save_backup(database, tmp_path / "saved.json")
    monkeypatch.setenv("VOICEASSIST_MODELS", str(tmp_path / "no models"))
    problems = restore_backup(new_computer, read_backup(tmp_path / "saved.json"))
    assert problems == [
        "Large Turbo isn't downloaded, so I keep the model that I have.",
        "my-voice isn't downloaded, so I keep the model that I have.",
        "Voice recognition isn't downloaded, so “Who can give commands” stays as it is.",
    ]
    assert new_computer.get("timer.warning") == 4 and len(new_computer.voices()) == 2


def test_settings_that_do_not_fit_together(database, saved):
    """Only a file from another version can have them. The rest of it is still used."""
    rewrite(saved, settings={"matcher.ask_score": 0.94, "assistant.name": "Dora"})
    (problem,) = restore_backup(database, read_backup(saved))
    assert problem.startswith("The settings stay as they were: ")
    assert database.get("assistant.name") == "Bea" and database.voices() == [VOICE]


# --- The window -----------------------------------------------------------------------------


@pytest.fixture
def main(qtbot, database):
    main = MainWindow(database)
    qtbot.addWidget(main)
    main.show()
    main.sidebar.setCurrentRow([main.sidebar.item(i).text() for i in range(9)].index("Settings"))
    return main


@pytest.fixture
def chosen(monkeypatch):
    """What the user chooses in the windows that ask for a file, and what they answer."""
    chosen = SimpleNamespace(path="", answer=True, asked=[])
    dialogs = panel_module.QFileDialog
    monkeypatch.setattr(dialogs, "getSaveFileName", lambda *_: (str(chosen.path), ""))
    monkeypatch.setattr(dialogs, "getOpenFileName", lambda *_: (str(chosen.path), ""))
    monkeypatch.setattr(panel_module, "suggested_place", lambda: Path("/nowhere/backup.json"))

    def confirm(_, question, *__):
        chosen.asked.append(question)
        return chosen.answer

    monkeypatch.setattr(panel_module, "confirm", confirm)
    return chosen


def test_saving_in_the_window(main, database, chosen, tmp_path):
    panel = main.settings.backup
    panel.save.click()
    assert panel.message.isHidden()  # Nothing was chosen.
    fill(database)
    chosen.path = tmp_path / "from 12.27"
    panel.save.click()
    assert panel.message.text() == "Saved as “from 12.27.json”." and chosen.asked == []
    assert read_backup(tmp_path / "from 12.27.json").voices == [VOICE]

    # The window that asks for the name didn't know that this ending would be added.
    database.delete_voice("Jonah")
    chosen.answer = False
    panel.save.click()
    assert chosen.asked == ["Replace “from 12.27.json”?"]
    assert read_backup(tmp_path / "from 12.27.json").voices == [VOICE]

    chosen.path = tmp_path / "missing" / "file" / "x.json"
    (tmp_path / "missing").write_text("a file, not a folder")
    panel.save.click()
    assert panel.message.text().startswith("I couldn't save the backup")
    assert panel.message.objectName() == "error"


def test_restoring_in_the_window(main, database, chosen, saved, data):
    settings, panel = main.settings, main.settings.backup
    database.set("assistant.name", "Cara")
    settings.refresh()
    panel.restore.click()
    assert chosen.asked == [] and panel.message.isHidden()  # Nothing was chosen.

    chosen.path, chosen.answer = saved, False
    panel.restore.click()
    assert "saved first" in chosen.asked[0] and database.get("assistant.name") == "Cara"
    assert not (data / BEFORE).exists()

    chosen.answer = True
    panel.restore.click()
    assert settings.fields["assistant.name"].text() == database.get("assistant.name") == "Bea"
    assert settings.profiles.box.itemText(0) == "Exam"
    assert panel.message.text() == (
        f"Everything from the backup is back. What you had before is in {data / BEFORE}."
    )
    main.sidebar.setCurrentRow(1)
    assert main.commands.table.item(0, 0).text() == "good morning ana"

    main.sidebar.setCurrentRow(7)
    assert panel.message.isHidden()
    chosen.path = data / "commands.json"
    panel.restore.click()
    assert panel.message.text() == "This file is not a backup of this app."


@pytest.mark.parametrize("asleep", [False, True])
def test_the_assistant_starts_again_with_it(
    main, database, chosen, saved, assistants, qtbot, asleep
):
    engine = main.engine
    mood = Mood.ASLEEP if asleep else Mood.LISTENING
    engine.start(asleep)
    qtbot.waitUntil(lambda: engine.mood is mood)
    database.clear_entries(NOTES)
    chosen.path = saved
    main.settings.backup.restore.click()
    assert "is back" in main.settings.backup.message.text()
    qtbot.waitUntil(lambda: len(assistants) == 2 and engine.mood is mood)
    assert engine.is_running and Shelf(database, NOTES, Note).get(3) == THINGS[NOTES]
    engine.stop(wait_seconds=3)
    qtbot.waitUntil(lambda: not engine.is_running)
    main.settings.backup.restore.click()
    assert len(assistants) == 2 and not engine.is_running  # It was off, so it stays off.


def test_a_busy_assistant_is_not_disturbed(main, database, chosen, saved, monkeypatch, qtbot):
    ready = threading.Event()
    monkeypatch.setattr(listening, "_STOP_SECONDS", 0.05)
    monkeypatch.setattr(runtime, "build_assistant", lambda *_, **__: ready.wait(5) and None)
    main.engine.start()
    database.clear_entries(NOTES)
    chosen.path = saved
    main.settings.backup.restore.click()
    assert "still finishing something" in main.settings.backup.message.text()
    assert database.entries(NOTES) == []
    ready.set()
    qtbot.waitUntil(lambda: not main.engine.is_running)


# --- The terminal ---------------------------------------------------------------------------


def test_backups_in_the_terminal(run, database, tmp_path, monkeypatch, data):
    fill(database)
    documents = tmp_path / "Documents"
    documents.mkdir()
    monkeypatch.setattr(backup, "known_folder", lambda _: documents)
    name = f"Voice Assistant {NOW:%Y-%m-%d}.json"
    for arguments, path in (
        ((), documents / name),
        ((str(tmp_path),), tmp_path / name),
        ((str(tmp_path / "mine.json"),), tmp_path / "mine.json"),
    ):
        assert run("backup", "save", *arguments) == (0, f"Saved: {path}\n", "")
        assert read_backup(path).commands == COMMANDS

    database.set("assistant.name", "Cara")
    code, output, _ = run("backup", "restore", str(tmp_path / "mine.json"))
    assert code == 0 and output.startswith("Restored the backup from ")
    assert f"What was here before: {data / BEFORE}" in output
    assert database.get("assistant.name") == "Bea"
    code, _, errors = run("backup", "restore", str(data / "commands.json"))
    assert (code, errors) == (1, "Error: This file is not a backup of this app.\n")


def test_the_terminal_does_not_restore_under_an_open_window(run, database, saved, qtbot):
    database.set("assistant.name", "Cara")
    window = OnlyOne(str(runtime.database_path()))
    assert window.is_first(b"")
    code, _, errors = run("backup", "restore", str(saved))
    assert code == 1 and "Close the window first" in errors
    assert database.get("assistant.name") == "Cara"
    window.close()
    assert run("backup", "restore", str(saved))[0] == 0
