"""Finding files without saying a name, and tidying Downloads without losing anything."""

import os
from datetime import datetime, timedelta

import pytest

from conftest import FakeDesktop
from voiceassist.actions import computer, finder, runner
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.files import FILES, Files, NumberedFile
from voiceassist.actions.finder import FOUND, Finder
from voiceassist.actions.runner import ActionRunner
from voiceassist.actions.tidy import TIDIED, Tidier, Tidying
from voiceassist.core.commands import Command
from voiceassist.core.dates import find_past
from voiceassist.storage.shelf import Shelf

NOW = datetime(2026, 12, 23, 15, 30)  # a Wednesday


@pytest.mark.parametrize(
    ("text", "start", "end", "rest"),
    [
        ("my files from today", "12-23", "12-23T15:31", "my files"),
        ("yesterday", "12-22", "12-23", ""),
        ("my photos from last week", "12-14", "12-21", "my photos"),
        ("this week", "12-21", "12-23T15:31", ""),
        ("quizzes of last month", "11-01", "12-01", "quizzes"),
        ("from this month about plants", "12-01", "12-23T15:31", "about plants"),
        ("since Monday", "12-21", "12-23T15:31", ""),
        ("from last Wednesday", "12-16", "12-17", ""),
        ("on Wednesday", "12-23", "12-23T15:31", ""),
        ("in the past week", "12-16T15:30", "12-23T15:31", ""),
        ("from the last 3 days", "12-20T15:30", "12-23T15:31", ""),
        ("in the last few days", "12-20T15:30", "12-23T15:31", ""),
        ("from three days ago", "12-20", "12-21", ""),
        ("from a couple of days ago", "12-21", "12-22", ""),
        ("two weeks ago", "12-09", "12-16", ""),
        ("from November", "11-01", "12-01", ""),
        ("from December 5th about plants", "12-05", "12-06", "about plants"),
        ("on the 5th of December", "12-05", "12-06", ""),
    ],
)
def test_words_for_the_past(text, start, end, rest):
    span, left = find_past(text, NOW)
    assert (span.start, span.end) == tuple(
        datetime.fromisoformat(f"2026-{d}") for d in (start, end)
    )
    assert left == rest


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("last year", "2025-01-01", "2026-01-01"),
        ("from 2024", "2024-01-01", "2025-01-01"),
        ("June 2025", "2025-06-01", "2025-07-01"),
        ("since June 2025", "2025-06-01", "2026-12-23T15:31"),
        ("from december 30", "2025-12-30", "2025-12-31"),  # This year's is still to come.
    ],
)
def test_words_for_other_years(text, start, end):
    span, _ = find_past(text, NOW)
    assert (span.start, span.end) == (datetime.fromisoformat(start), datetime.fromisoformat(end))


@pytest.mark.parametrize(
    "text", ["grade 7 quiz", "files that may be lost", "unit 3", "march past", "February 30", ""]
)
def test_other_words_are_not_about_time(text):
    assert find_past(text, NOW)[0] is None


# --- Finding ----------------------------------------------------------------------------------


@pytest.fixture
def cupboard(database, tmp_path):
    """A folder that may be searched, and a finder. `opened` is what it opened."""
    folder, opened = tmp_path / "School", []
    ages = {
        "Photosynthesis lesson.pptx": 1,
        "Quiz_3-plants (final).docx": 8,
        "Quiz 4.pdf": 3,
        "class photo.JPG": 9,
        "old/Grade7B seating.ods": 100,
        "old/mathquiz.odt": 400,
        ".hidden quiz.pdf": 1,
        ".git/quiz.pdf": 1,
        "quiz.py": 1,
        "node_modules/quiz.html": 1,
    }
    for name, days in ages.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        at = (NOW - timedelta(days=days)).timestamp()
        os.utime(path, (at, at))
    (folder / "quiz link.pdf").symlink_to("/etc/hostname")
    shelf = Shelf(database, FILES, NumberedFile)
    files = Files(shelf, opened.append, opened.append)
    found = Shelf(database, FOUND, NumberedFile)
    cupboard = Finder(files, found, clock=lambda: NOW)
    cupboard.names = lambda: [e.value.path.name for e in found.all()]
    cupboard.shelf, cupboard.folder, cupboard.opened = shelf, folder, opened
    shelf.add(NumberedFile(str(folder)))
    return cupboard


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("quiz", ["Quiz 4.pdf", "Quiz_3-plants (final).docx", "mathquiz.odt"]),
        ("with quizzes", ["Quiz 4.pdf", "Quiz_3-plants (final).docx", "mathquiz.odt"]),
        ("about plants from last week", ["Quiz_3-plants (final).docx"]),
        ("photos of my classes", ["class photo.JPG"]),
        ("that are called quiz three", ["Quiz_3-plants (final).docx"]),
        ("PDF files", ["Quiz 4.pdf"]),
        ("documents from the last 10 days", ["Quiz 4.pdf", "Quiz_3-plants (final).docx"]),
        ("presentation about photo synthesis", ["Photosynthesis lesson.pptx"]),
        ("pictures from last week", ["class photo.JPG"]),
        ("grade seven spreadsheets", ["Grade7B seating.ods"]),
        ("the newest files", None),
    ],
)
def test_files_are_found_by_kind_age_and_name(cupboard, text, names):
    try:
        said = cupboard.find(text)
    except NeedsYes as question:
        said = str(question)
    everything = ["Photosynthesis lesson.pptx", "Quiz 4.pdf", "Quiz_3-plants (final).docx"]
    everything += ["class photo.JPG", "Grade7B seating.ods", "mathquiz.odt"]
    assert cupboard.names() == (names or everything)
    assert not any(name.split(".")[0].lower() in said.lower() for name in everything)


def test_what_it_says(cupboard):
    assert cupboard.find("quiz") == (
        "I found 3 files: 2 text documents and 1 PDF. They are on the Files page. "
        "“Open result 1” opens the newest."
    )
    with pytest.raises(NeedsYes, match="one file, a presentation. Shall I open it") as question:
        cupboard.find("presentations")
    assert question.value.go_on() == "Opening result 1."
    assert [path.name for path in cupboard.opened] == ["Photosynthesis lesson.pptx"]
    with pytest.raises(ActionError, match="no file like that"):
        cupboard.find("volcanoes")
    assert cupboard.names() == []  # so that "open result 1" cannot open an older find
    with pytest.raises(ActionError, match="Say what to look for"):
        cupboard.find("my files")


def test_a_found_file_can_get_a_number(cupboard, monkeypatch):
    opened = []
    monkeypatch.setattr("voiceassist.actions.files.desktop_open", opened.append)
    cupboard.find("quiz")
    assert cupboard.do("open", 2) == "Opening result 2."
    assert opened == [str(cupboard.folder / "Quiz_3-plants (final).docx")]
    assert cupboard.do("keep", 2) == "Result 2 is file 2 now."
    assert cupboard.do("keep", 2) == "Result 2 is file 2 now."  # and not a second number
    assert cupboard.shelf.get(2).path.name == "Quiz_3-plants (final).docx"
    (cupboard.folder / "Quiz 4.pdf").unlink()
    with pytest.raises(ActionError, match="can't open result 1 any more"):
        cupboard.do("open", 1)
    with pytest.raises(ActionError, match="There is no result 7"):
        cupboard.do("open", 7)


def test_only_folders_of_the_files_page_are_searched(cupboard, tmp_path):
    (tmp_path / "quiz of somebody else.pdf").touch()
    cupboard.find("quiz")
    assert len(cupboard.names()) == 3
    cupboard.shelf.add(NumberedFile(str(cupboard.folder / "old")))  # inside the other one
    cupboard.find("quiz")
    assert len(cupboard.names()) == 3
    cupboard.shelf.clear()
    with pytest.raises(ActionError, match="Add a folder on the Files page"):
        cupboard.find("quiz")


def test_a_huge_folder_does_not_take_forever(cupboard, monkeypatch):
    monkeypatch.setattr(finder, "_MOST_SECONDS", 0)
    with pytest.raises(ActionError, match="no file like that.*so I stopped looking"):
        cupboard.find("quiz")


# --- Tidying ----------------------------------------------------------------------------------


@pytest.fixture
def downloads(tmp_path):
    folder = tmp_path / "Downloads"
    (folder / "my own folder").mkdir(parents=True)
    (folder / "Pictures").mkdir()
    (folder / "Pictures" / "cat.png").write_text("the older cat")
    for name in ("cat.png", "report.PDF", "slides.pptx", "app.deb", "songs.zip", "thing.xyz"):
        (folder / name).write_text(name)
    for name in (".secret.pdf", "film.mp4", "film.mp4.part", "numbered.pdf", "new.pdf"):
        (folder / name).write_text(name)
    for path in folder.iterdir():
        os.utime(path, (1_000, 1_000))
    os.utime(folder / "new.pdf", (9_990, 9_990))
    return folder


@pytest.fixture
def tidier(database, downloads):
    return Tidier(
        Shelf(database, TIDIED, Tidying),
        lambda: downloads,
        lambda: {str(downloads / "numbered.pdf")},
        clock=lambda: 10_000,
    )


def tree(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def test_tidying_and_putting_everything_back(tidier, downloads):
    before = tree(downloads)
    with pytest.raises(NeedsYes, match="There are 6 loose files in your Downloads folder") as ask:
        tidier.do("downloads")
    assert tree(downloads) == before  # Nothing happens before the "yes".
    assert ask.value.go_on() == "Sorted 6 files into 6 folders. “Put them back” undoes it."
    assert tree(downloads) == sorted(
        [".secret.pdf", "film.mp4", "film.mp4.part", "numbered.pdf", "new.pdf"]
        + ["Archives/songs.zip", "Other files/thing.xyz", "PDFs/report.PDF", "Pictures/cat.png"]
        + ["Pictures/cat (2).png", "Presentations/slides.pptx", "Programs/app.deb"]
    )
    assert (downloads / "Pictures" / "cat.png").read_text() == "the older cat"
    assert tidier.do("downloads") == "Your Downloads folder is already tidy."
    (downloads / "PDFs" / "report.PDF").unlink()
    (downloads / "app.deb").write_text("a newer one")
    assert tidier.do("undo") == "Put 4 files back. 2 had been moved or changed meanwhile."
    assert (downloads / "cat.png").read_text() == "cat.png"
    assert (downloads / "app.deb").read_text() == "a newer one"
    assert sorted(p.name for p in downloads.iterdir() if p.is_dir()) == [
        *("Pictures", "Programs", "my own folder")
    ]
    with pytest.raises(ActionError, match="nothing to put back"):
        tidier.do("undo")


def test_a_file_in_the_way_of_a_folder(tidier, downloads):
    (downloads / "PDFs").write_text("a file, not a folder")
    assert tidier.tidy().startswith("Sorted 5 files into 5 folders.")
    assert (downloads / "report.PDF").exists()


def test_no_downloads_folder(database, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    tidier = Tidier(Shelf(database, TIDIED, Tidying), lambda: tmp_path, set)
    with pytest.raises(ActionError, match="can't find your Downloads folder"):
        tidier.ask()


def test_undo_means_the_tidying_right_after_it(database, downloads, monkeypatch):
    monkeypatch.setattr(computer.machine, "known_folder", lambda _: downloads)
    pressed = []
    office = type(
        "Office", (), {"open": 0, "new": 0, "text": 0, "do": lambda *a: pressed.append(a)}
    )
    monkeypatch.setattr(runner, "Desktop", FakeDesktop)
    carrier = ActionRunner(database, office())
    undo = Command(["undo"], "office.run", "Undo")

    def tidy():
        with pytest.raises(NeedsYes) as question:
            carrier.run(Command(["tidy"], "computer.run", "tidy downloads"))
        question.value.go_on()

    tidy()
    assert carrier.run(undo).startswith("Put ") and not pressed
    carrier.run(undo)  # From now on, it is about the document again.
    assert len(pressed) == 1
    tidy()
    carrier.run(Command(["time"], "clock.time"))
    carrier.run(undo)
    assert len(pressed) == 2
    assert carrier.run(Command(["back"], "computer.run", "tidy undo")).startswith("Put ")
