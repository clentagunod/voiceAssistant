"""What can be opened by voice can also be closed, and nobody ever hears the name of a file."""

import subprocess
import sys
from pathlib import Path

import pytest

from conftest import FakeDesktop, window, word_vectors
from voiceassist.actions import windows as windows_module
from voiceassist.actions.apps import OWN_APPS, OwnApp
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import NumberedFile
from voiceassist.actions.runner import ActionRunner
from voiceassist.core.matcher import Decision, Matcher
from voiceassist.storage.shelf import Shelf
from voiceassist.system import is_started_with, wait_for

WRITER = "libreoffice-writer"
IMPRESS = "libreoffice-impress"
CODE = "com.microsoft.vscode"


class FakeOffice:
    """LibreOffice, which knows the windows of its files. A running slideshow holds one back."""

    new = text = open = None  # not needed here

    def __init__(self, desktop):
        self.desktop, self.windows, self.shown, self.saved = desktop, {}, None, []

    def titles(self, path, end_show):
        name = path.name if path else self.shown
        if end_show and name == self.shown:
            self.shown = None
            self.desktop.open = [w for w in self.desktop.open if "Presenting" not in w.title]
        return self.windows.get(name, [])

    def save(self, path):
        self.saved.append(path.name)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(windows_module, "_CLOSING_SECONDS", 0.2)


@pytest.fixture
def desktop():
    return FakeDesktop()


@pytest.fixture
def office(desktop):
    return FakeOffice(desktop)


@pytest.fixture
def say(make_assistant, database, desktop, office, library, menu, files):
    """Says it with a saved voice and without the name. Returns the reply, None if ignored."""
    menu("firefox", Name="Firefox Web Browser", Categories="WebBrowser;")
    menu("code", Name="Visual Studio Code", StartupWMClass=CODE)
    Shelf(database, OWN_APPS, OwnApp).add(OwnApp("my project", "code", files.get(3).place))
    library.reload()
    library.switch(library.find("app.open", "calculator"), True)
    assistant = make_assistant(library=library, others=Matcher(word_vectors, 0.72, 0.60))
    assistant.runner = ActionRunner(database, office, library.may_open, desktop)

    def say(text, voice="Clent"):
        outcome = assistant.handle(text, voice=voice)
        return outcome and outcome.message

    say.assistant = assistant
    return say


def titles(desktop):
    return [w.title for w in desktop.open]


@pytest.fixture
def add(files, tmp_path):
    """Puts a file on the Files page. Returns its number."""

    def add(name, opens="", is_folder=False):
        place = tmp_path / "private" / name
        place.mkdir() if is_folder else place.touch()
        return files.add(NumberedFile(str(place), opens))

    return add


# --- Closing one of several -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind", "title"),
    [
        ("worksheet.pdf", "xreader", "worksheet.pdf — A different title"),
        ("class photo.png", "xviewer", "class photo.png"),
        ("notes.txt", "xed", "notes.txt (~/private)"),
        ("field trip.mp4", "vlc", "field trip.mp4 - VLC media player"),
        ("table.csv", "mousepad", "*table.csv - Mousepad"),
    ],
)
def test_only_the_window_of_that_file_closes(say, desktop, add, name, kind, title):
    others = [window(kind, f"my {title}", 2), window(kind, f"other{title}", 3), window("nemo")]
    desktop.open = [*others, window(kind, title, 4)]
    number = add(name)
    assert say(f"close file {number}") == f"Closing file {number}."
    assert desktop.open == others
    assert say(f"exit file number {number}") in (
        f"File {number} isn't open.",
        f"I don't see file {number}. If it is behind another tab, go to that tab first.",
    )
    assert desktop.open == others


@pytest.mark.parametrize("kind", ["nemo", "thunar"])
def test_a_folder_closes_only_in_a_file_manager(say, desktop, add, kind):
    number = add("homework", is_folder=True)
    others = [window("xed", "homework (~/private)", 2), window(kind, "homework2", 3)]
    desktop.open = [*others, window(kind, "homework", 4)]
    assert say(f"close file {number}") == f"Closing file {number}."
    assert desktop.open == others


def test_only_the_tab_of_the_file_closes(say, desktop, add):
    number = add("notes.txt")
    desktop.open = [window("xed", "notes.txt (~/private)", 1)]
    desktop.behind[1] = ["shopping (~)"]
    assert say(f"close file {number}") == f"Closing file {number}."
    assert titles(desktop) == ["shopping (~)"]
    # Now it could be behind this tab, which no program tells.
    desktop.behind[1] = ["notes.txt (~/private)"]
    assert say(f"close file {number}").startswith(f"I don't see file {number}. If it is behind")
    assert titles(desktop) == ["shopping (~)"]


def test_an_editor_without_any_tab_closes_too(say, desktop, add):
    number = add("notes.txt")
    desktop.open = [window("xed", "notes.txt (~/private)", 1)]
    desktop.behind[1] = ["Xed"]
    say(f"close file {number}")
    assert desktop.open == []


def test_of_two_that_look_alike_none_closes(say, desktop, add):
    number = add("photo.png")
    desktop.open = [window("xviewer", "photo.png", 1), window("xviewer", "photo.png", 2)]
    assert say(f"close file {number}").startswith("I see more than one window like that.")
    assert len(desktop.open) == 2


def test_a_program_is_known_by_the_file_it_was_started_with(say, desktop, add, tmp_path):
    """Some players show the title of a song. Then only the program itself tells."""
    number, other = add("song.mp3"), add("other.mp3")
    place = tmp_path / "private" / "song.mp3"
    wait = [sys.executable, "-c", "import time; time.sleep(30)"]
    with subprocess.Popen([*wait, place.as_uri()]) as player:
        try:
            assert wait_for(lambda: is_started_with(player.pid, place), 3)
            assert not is_started_with(player.pid, tmp_path / "private" / "other.mp3")
            shown = window("vlc", "Bahay Kubo - VLC media player", 1)
            desktop.open = [shown.__class__(**{**vars(shown), "process": player.pid})]
            assert say(f"close file {other}") == f"File {other} isn't open."
            assert say(f"close file {number}") == f"Closing file {number}."
        finally:
            player.kill()
    assert desktop.open == []


# --- LibreOffice ----------------------------------------------------------------------------


def presenting(desktop, office):
    """File 1 as a slideshow, next to a letter in another window."""
    office.windows["secret plans.pptx"] = ["secret plans.pptx — LibreOffice Impress"]
    office.shown = "secret plans.pptx"
    letter = window(WRITER, "letter.odt — LibreOffice Writer", 3)
    desktop.open = [
        window("soffice", "Presenting: secret plans", 1),
        window(IMPRESS, "secret plans.pptx — LibreOffice Impress", 2),
        letter,
    ]
    return letter


@pytest.mark.parametrize("said", ["close file 1", "exit file number 1", "close the file"])
def test_a_presentation_closes_during_its_slideshow(say, desktop, office, said):
    letter = presenting(desktop, office)
    assert say(said) in ("Closing file 1.", "Closing the file.")
    assert office.shown is None and desktop.open == [letter]


def test_switching_to_a_presentation_does_not_end_its_slideshow(say, desktop, office):
    presenting(desktop, office)
    desktop.open.reverse()
    say("switch to file 1")
    assert office.shown and desktop.open[0].title == "Presenting: secret plans"


def test_an_empty_libreoffice_does_not_stay(say, desktop, office):
    presenting(desktop, office)
    desktop.open[2] = window("libreoffice-startcenter", "LibreOffice", 3)
    say("close file 1")
    assert desktop.open == []


def test_libreoffice_saves_by_itself(say, desktop, office):
    presenting(desktop, office)
    assert say("save file 1") == "Saving file 1."
    assert office.saved == ["secret plans.pptx"] and desktop.done == []


# --- Nothing is lost ------------------------------------------------------------------------


def test_a_program_that_asks_about_changes_stays_open(say, desktop, office, add):
    number = add("notes.txt")
    desktop.open = [window("xed", "*notes.txt (~/private)", 1)]
    desktop.asking = {1, 2}
    asks = "File {} is still open. It may be asking about your changes."
    assert say(f"close file {number}") == asks.format(number)
    presenting(desktop, office)
    assert say("close file 1") == asks.format(1)
    assert "secret plans.pptx — LibreOffice Impress" in titles(desktop)
    assert {what for what, *_ in desktop.done} == {"press", "close"}  # and nothing was forced


def test_other_programs_get_the_usual_keys_to_save(say, desktop, add):
    number = add("notes.txt")
    desktop.open = [window("nemo", "x", 1), window("xed", "*notes.txt (~/private)", 2)]
    assert say(f"save file {number}") == f"Saving file {number}."
    assert desktop.done == [("press", "ctrl+s")] and desktop.open[0].kind == "xed"


# --- Websites -------------------------------------------------------------------------------


def test_it_asks_before_it_closes_a_page(say, desktop):
    desktop.open = [window("firefox", "News", 1)]
    desktop.behind[1] = ["Mail"]
    assert (
        say("close file 4") == "I can't tell which tab is file 4. Should I close the one in front?"
    )
    assert titles(desktop) == ["News"]
    assert say("yes") == "Closing the tab."
    assert titles(desktop) == ["Mail"]
    assert say("save file 4") == "I can't save file 4, because it is a page in the browser."


# --- Apps -----------------------------------------------------------------------------------


def test_an_allowed_app_needs_no_name(say, desktop):
    desktop.open = [window("gnome-calculator", "Calculator", 1), window("firefox", "News", 2)]
    say("minimize calculator")
    say("Ana, switch to Firefox")
    say("maximize calculator")
    assert desktop.open[0].kind == "gnome-calculator"  # also if it was hidden
    assert [what for what, _ in desktop.done] == ["minimize", "maximize"]
    say("Ana, switch to Firefox")
    say("switch to calculator")
    assert desktop.open[0].kind == "gnome-calculator"
    assert say("exit calculator") == "Closing Calculator."
    assert say("close calculator") == "Calculator isn't open."
    assert say("close Firefox") is None  # That one is not ticked.
    assert titles(desktop) == ["News"]
    assert say("Ana, close Firefox") == "Closing Firefox Web Browser."
    assert desktop.open == []


def test_a_project_closes_without_the_other_windows_of_its_app(say, desktop):
    others = [window(CODE, "thesis - Visual Studio Code", 1), window("nemo", "grades 7B", 2)]
    project = window(CODE, "main.py - grades 7B - Visual Studio Code", 3)
    desktop.open = [*others, project]
    assert say("close my project") == "Closing my project."
    assert desktop.open == others
    assert say("close my project") == "My project isn't open."


# --- What must not happen -------------------------------------------------------------------


@pytest.mark.parametrize("verb", ["print", "remove", "delete", "send", "copy", "rename"])
def test_other_verbs_never_open_or_change_a_file(say, desktop, office, verb):
    presenting(desktop, office)
    before = titles(desktop)
    say.assistant.runner._handlers["file.open"] = lambda _: pytest.fail("It was opened.")
    for sentence in (f"{verb} file number 1", f"{verb} file 1"):
        say(sentence)
    assert titles(desktop) == before and desktop.done == [] and office.saved == []


@pytest.mark.parametrize("thing", ["note", "reminder", "slide", "tab"])
def test_a_file_is_not_taken_for_something_else(say, thing):
    """Or a quick "yes" would delete a note instead."""
    for heard, other in (("file", thing), (thing, "file")):
        for verb in ("delete", "close", "hide", "open"):
            match = say.assistant.match(f"{verb} {heard} number 2")
            is_ignored = match.decision is Decision.IGNORE
            assert is_ignored or f"{other} " not in f"{match.phrase} "


def test_there_is_no_such_file(say):
    for what in ("close", "switch to", "minimize", "maximize", "save"):
        assert say(f"{what} file 9") == "There is no file 9."


def test_exit_alone_only_ends_the_slideshow(say, desktop, office, monkeypatch):
    presenting(desktop, office)
    ended = []
    say.assistant.runner._handlers["presentation.close"] = ended.append
    for sentence in ("exit", "close the presentation", "exit the powerpoint"):
        say(sentence)
    assert len(ended) == 3 and len(desktop.open) == 3


def test_no_name_is_said_or_saved(say, desktop, office, database, add):
    numbers = [1, 4, add("notes about Ben.txt"), add("Ben.png")]
    presenting(desktop, office)
    desktop.open += [
        window("xed", "notes about Ben.txt (~)", 5),
        window("xviewer", "Ben.png", 6),
        window("xviewer", "Ben.png", 7),
        window("firefox", "private", 8),
    ]
    desktop.asking = {5}
    for number in numbers:
        for what in ("switch to", "minimize", "save", "close"):
            say(f"{what} file {number}")
    say("close the file")
    said = " ".join(say.assistant.test.speaker.said)
    events = " ".join(map(str, say.assistant.test.events))
    history = " ".join(map(str, database.history()))
    assert len(database.history()) >= 16
    for secret in ("secret", "plans", "Ben", "notes", "private", "letter"):
        assert secret not in said + events + history


def test_a_file_that_is_gone_can_still_be_closed(say, desktop, add, tmp_path):
    number = add("notes.txt")
    Path(tmp_path / "private" / "notes.txt").unlink()
    desktop.open = [window("xed", "notes.txt (~/private)", 1)]
    assert say(f"close file {number}") == f"Closing file {number}."


def test_a_closed_libreoffice_is_no_problem(say):
    with pytest.raises(ActionError, match="No window is open"):
        say.assistant.runner._computer.run("file close", None)
    assert say("close file 1") == "File 1 isn't open."
