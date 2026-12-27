"""Files are opened by number, and nobody ever hears or sees their names."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import word_vectors
from voiceassist.actions import impress as impress_module
from voiceassist.actions.apps import OWN_APPS, OwnApp
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import FILES, KIND_OF, Files, NumberedFile, is_url
from voiceassist.actions.impress import ImpressController
from voiceassist.actions.runner import ActionRunner
from voiceassist.core.commands import Command
from voiceassist.core.matcher import Matcher
from voiceassist.storage.shelf import Shelf


@pytest.fixture
def opened(monkeypatch):
    """What would have been started on this computer."""
    calls = []
    monkeypatch.setattr("subprocess.Popen", lambda args, **_: calls.append(tuple(args)))
    return calls


@pytest.fixture
def slides():
    return []


@pytest.fixture
def shelf(database):
    return Shelf(database, FILES, NumberedFile)


@pytest.fixture
def sites():
    return []


@pytest.fixture
def open_file(shelf, slides, sites):
    return Files(shelf, slides.append, sites.append).open


def test_each_kind_opens_in_its_own_way(files, open_file, opened, slides, sites):
    names = {e.number: Path(e.value.place).name for e in files.all()}
    assert names == {
        1: "secret plans.pptx",
        2: "letter to the principal.odt",
        3: "grades 7B",
        4: "private",
    }
    assert open_file(1) == "Opening file 1."
    assert [path.name for path in slides] == ["secret plans.pptx"]
    for number in (2, 3, 4):
        assert open_file(number) == f"Opening file {number}."
    assert opened == [("/usr/bin/xdg-open", files.get(number).place) for number in (2, 3)]
    assert sites == ["https://example.org/private"]


def test_a_saved_web_page_opens_in_the_browser_too(shelf, open_file, sites, tmp_path):
    (tmp_path / "my quiz.html").touch()
    shelf.add(NumberedFile(str(tmp_path / "my quiz.html")))
    open_file(1)
    assert sites == [f"file://{tmp_path}/my%20quiz.html"]


def test_a_presentation_can_open_for_editing(files, open_file, opened, slides):
    place = files.get(1).place
    files.put(1, NumberedFile(place, "edit"))
    open_file(1)
    assert (slides, opened) == ([], [("/usr/bin/xdg-open", place)])


def test_a_file_can_have_an_app_of_its_own(files, open_file, opened, menu):
    menu("code", Exec="code --new-window %F")
    files.put(3, NumberedFile(files.get(3).place, "code"))
    open_file(3)
    assert opened == [("code", "--new-window", files.get(3).place)]
    files.put(3, NumberedFile(files.get(3).place, "gone"))
    with pytest.raises(ActionError, match="The app for file 3 isn't installed any more"):
        open_file(3)


def test_there_is_no_shell(shelf, open_file, opened, tmp_path):
    path = tmp_path / "notes; rm -rf $HOME.pdf"
    path.touch()
    shelf.add(NumberedFile(str(path)))
    open_file(1)
    assert opened == [("/usr/bin/xdg-open", str(path))]


@pytest.mark.parametrize("name", ["run.sh", "app.desktop", "tool.py", "noextension"])
def test_programs_and_unknown_kinds_need_an_app(shelf, open_file, opened, tmp_path, name):
    (tmp_path / name).touch()
    shelf.add(NumberedFile(str(tmp_path / name)))
    with pytest.raises(ActionError, match="Choose an app for file 1"):
        open_file(1)
    assert opened == []


def test_a_link_cannot_disguise_a_program(shelf, open_file, opened, tmp_path):
    (tmp_path / "evil.desktop").touch()
    (tmp_path / "notes.pdf").symlink_to(tmp_path / "evil.desktop")
    shelf.add(NumberedFile(str(tmp_path / "notes.pdf")))
    with pytest.raises(ActionError):
        open_file(1)
    assert opened == []


def test_a_number_that_does_not_exist(files, open_file):
    with pytest.raises(ActionError, match=r"^There is no file 9\.$"):
        open_file(9)


def test_a_file_that_is_gone_is_not_named(files, open_file):
    Path(files.get(2).place).unlink()
    with pytest.raises(ActionError) as error:
        open_file(2)
    assert str(error.value) == "I can't find file 2 any more. Choose it again on Files."


def test_numbers_stay_with_their_file(shelf):
    for place in "abc":
        shelf.add(NumberedFile(place))
    shelf.remove(2)
    assert [(e.number, e.value.place) for e in shelf.all()] == [(1, "a"), (3, "c")]
    assert shelf.add(NumberedFile("d")) == 2  # the first number that is free
    assert shelf.get(9) is None and not shelf.remove(9)


def test_what_kind_of_file_it_is(files):
    about = Files(files, print, print).about
    assert about(1) == "File 1 is a presentation."
    assert about(2) == "File 2 is a text document."
    assert about(3) == "File 3 is a folder."
    assert about(4) == "File 4 is a website."


def test_how_many_there_are(shelf):
    count = Files(shelf, print, print).count
    assert count() == "There are no files yet. Add them on the Files page."
    shelf.add(NumberedFile("a"))
    assert count() == "There is one file, number 1."
    shelf.add(NumberedFile("b"))
    assert count() == "There are 2 files, from number 1 to 2."
    shelf.put(7, NumberedFile("c"))
    assert count() == "There are 3 files: number 1, 2, 7."


def test_the_usual_office_files_are_known():
    known = {".odt", ".ods", ".odp", ".odg", ".docx", ".xlsx", ".pptx", ".pdf", ".png", ".mp4"}
    assert known <= set(KIND_OF)
    assert not {".sh", ".py", ".desktop", ".exe", ".jar", ".appimage"} & set(KIND_OF)


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("https://example.org/a?b=1", True),
        ("http://localhost:8080", True),
        ("file:///etc/passwd", False),
        ("javascript:alert(1)", False),
        ("/home/me/a.pdf", False),
        ("https://", False),
        ("https://[bad", False),
    ],
)
def test_only_real_web_addresses_count(text, result):
    assert is_url(text) is result


# --- Said to the assistant ------------------------------------------------------------------


@pytest.fixture
def make_runner(database, slides):
    """One that only writes down what it would show."""
    impress = SimpleNamespace(open=slides.append, new=None, text=None)
    return lambda may_open=lambda _: True: ActionRunner(database, impress, may_open)


@pytest.fixture
def assistant(make_assistant, library, files, make_runner):
    assistant = make_assistant(library=library, others=Matcher(word_vectors, 0.72, 0.60))
    assistant.runner = make_runner()
    return assistant


def test_open_file_number_1(assistant, slides, database):
    assert assistant.handle("Ana, open file number one.").message == "Opening file 1."
    assert [path.name for path in slides] == ["secret plans.pptx"]
    assert assistant.handle("Ana, open file number 9").message == "There is no file 9."
    assert assistant.handle("Ana, open a file").message == "Which number?"


def test_no_name_is_ever_said_or_saved(assistant, database, opened, files, tmp_path):
    for number in range(1, 6):
        assistant.handle(f"Ana, open file number {number}")
        assistant.handle(f"Ana, what is file {number}")
    Path(files.get(2).place).unlink()
    assistant.handle("Ana, open file number 2")
    assistant.handle("Ana, how many files do I have")
    said = " ".join(assistant.test.speaker.said)
    saved = " ".join(str(entry) for entry in database.history())
    events = " ".join(map(str, assistant.test.events))
    assert len(database.history()) == 12
    for secret in (
        "secret",
        "plans",
        "letter",
        "principal",
        "grades",
        "example.org",
        str(tmp_path),
    ):
        assert secret not in said + saved + events


@pytest.mark.parametrize(
    ("load", "problem"),
    [
        (lambda *_: None, "LibreOffice couldn't open that file."),
        (lambda *_: 1 / 0, "LibreOffice couldn't open that file."),
        (lambda *_: "a letter", "That file is not a presentation."),
    ],
)
def test_a_presentation_that_does_not_open_is_not_named(
    assistant, database, monkeypatch, load, problem
):
    impress = ImpressController()
    uno = SimpleNamespace(systemPathToFileUrl=str)
    monkeypatch.setattr(impress_module, "load_uno", lambda: uno)
    monkeypatch.setattr(
        impress, "_desktop", lambda start: SimpleNamespace(loadComponentFromURL=load)
    )
    monkeypatch.setattr(impress, "_find_open", lambda *_: None)
    assistant.runner = ActionRunner(database, impress)
    assert assistant.handle("Ana, open file number 1").message == problem
    assert "secret" not in f"{assistant.test.speaker.said} {database.history()}"


def test_the_ai_model_never_gets_a_name(library, commands, files):
    texts = str(library.choices(commands))
    for name in ("secret plans", "letter to the principal", "grades 7B", "example.org"):
        assert name not in texts


# --- Apps that the user added ---------------------------------------------------------------


@pytest.fixture
def own_apps(database):
    return Shelf(database, OWN_APPS, OwnApp)


def test_an_app_with_a_project_to_open(own_apps, make_runner, menu, library, opened, tmp_path):
    menu("code", Name="Visual Studio Code")
    own_apps.add(OwnApp("my thesis", "code", str(tmp_path)))
    library.reload()
    item = library.find("app.open", "own-1")
    assert "open my thesis" in item.phrases and library.may_open("own-1")
    command = Command(["x"], "app.open", "own-1")
    assert make_runner(library.may_open).run(command) == "Opening my thesis."
    assert opened == [("code", str(tmp_path))]


def test_a_program_that_is_not_in_the_menu(own_apps, make_runner, opened):
    program = shutil.which("true")
    own_apps.add(OwnApp("true thing", program))
    make_runner().run(Command(["x"], "app.open", "own-1"))
    assert opened == [(program,)]


def test_an_own_app_wins_over_one_in_the_menu(own_apps, library):
    own_apps.add(OwnApp("Calculator", shutil.which("true")))
    library.reload()
    assert "open calculator" in library.find("app.open", "own-1").phrases
    assert "open calculator" not in library.find("app.open", "calculator").phrases


def test_a_removed_app_does_not_open(make_runner, opened):
    with pytest.raises(ActionError, match="isn't installed"):
        make_runner().run(Command(["x"], "app.open", "own-5"))
    assert opened == []


def test_apps_without_a_program_are_not_offered(menu, library, tmp_path):
    menu("ghost", Name="Ghost")
    library.reload()
    assert library.find("app.open", "ghost")
    (tmp_path / "programs" / "ghost").unlink()
    library.reload()
    assert library.find("app.open", "ghost") is None
