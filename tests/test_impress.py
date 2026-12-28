"""Drives a real slideshow. Runs only on a virtual screen, so it never takes over yours:

VOICEASSIST_IMPRESS_TEST=1 xvfb-run -a pytest tests/test_impress.py
"""

import contextlib
import itertools
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

import pytest

from voiceassist.actions import impress as impress_module
from voiceassist.actions.errors import ActionError
from voiceassist.actions.impress import ImpressController, ImpressError, _aside
from voiceassist.actions.impress import _state_of as state_of
from voiceassist.actions.office import office_commands
from voiceassist.actions.slides import Slides
from voiceassist.system import run_tool, wait_for

SLIDES = Path(__file__).with_name("slides.pptx")
_COPIES = itertools.count()  # Every test has a LibreOffice of its own.

pytestmark = [
    pytest.mark.impress,
    pytest.mark.skipif(
        os.environ.get("VOICEASSIST_IMPRESS_TEST") != "1" or not shutil.which("soffice"),
        reason="needs LibreOffice and a virtual screen",
    ),
]


@pytest.fixture
def deck(tmp_path):
    """A copy, because LibreOffice locks the original while the user has it open."""
    return shutil.copy(SLIDES, tmp_path / "deck.pptx")


@pytest.fixture
def impress(tmp_path):
    """A controller with its own LibreOffice profile, apart from the user's."""
    pipe = f"test-{os.getpid()}-{next(_COPIES)}"
    controller = ImpressController([f"-env:UserInstallation=file://{tmp_path}/profile"], pipe)
    yield controller

    def close():
        desktop = controller._connect()
        for document in controller._documents(desktop):
            document.close(True)
        desktop.terminate()

    # An open window, such as "Save as", keeps it from closing.
    with contextlib.suppress(Exception):
        _aside(close, 10)
    pattern = f"name={pipe};urp"
    if not wait_for(lambda: run_tool("pgrep", "-f", pattern) is None, 3):
        subprocess.run(["pkill", "-9", "-f", pattern], check=False)


def wait_for_slide(impress, index):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and impress.slide_index() != index:
        time.sleep(0.1)
    assert impress.slide_index() == index


def test_full_slideshow(impress, deck):
    with pytest.raises(ImpressError, match="No slideshow is running"):
        impress.next()
    impress.open(deck)
    wait_for_slide(impress, 0)
    with pytest.raises(ImpressError, match="first slide"):
        impress.previous()
    impress.next()
    wait_for_slide(impress, 1)
    impress.next()
    wait_for_slide(impress, 2)
    impress.previous()
    wait_for_slide(impress, 1)
    impress.last()
    wait_for_slide(impress, 3)
    with pytest.raises(ImpressError, match="last slide"):
        impress.next()
    impress.first()
    wait_for_slide(impress, 0)
    impress.open(deck)  # already running: must not open a second copy
    # LibreOffice lists a document once per window, so compare identities.
    documents = impress._documents(impress._connect())
    assert len({document.RuntimeUID for document in documents}) == 1
    impress.end()
    time.sleep(0.5)
    with pytest.raises(ImpressError, match="No slideshow is running"):
        impress.next()


def test_works_when_libreoffice_is_already_open(impress, deck):
    subprocess.Popen(
        ["soffice", "--norestore", "--nologo", "--writer", *impress._extra_arguments],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(6)
    impress.open(deck)
    wait_for_slide(impress, 0)
    impress.next()
    wait_for_slide(impress, 1)


def test_the_windows_of_a_file_are_known(impress, deck, tmp_path):
    other = Path(shutil.copy(deck, tmp_path / "other.pptx"))
    link = tmp_path / "link.pptx"
    link.symlink_to(deck)
    impress.open(Path(deck))
    title = "deck.pptx — LibreOffice Impress"
    for path in (Path(deck), link, None):  # None is the one that is presented.
        during = impress.titles(path, False)
        # The slideshow itself counts as "deck.pptx : 2", but its window has another title.
        assert title in during and all(shown.startswith("deck.pptx") for shown in during)
    assert impress.titles(other, True) == []
    wait_for_slide(impress, 0)  # and that did not end the slideshow
    assert impress.titles(None, True) == [title]
    with pytest.raises(ImpressError, match="No slideshow is running"):
        impress.next()
    assert impress.titles(None, True) == []


def test_a_file_is_saved_only_if_it_is_open(impress, tmp_path):
    letter = tmp_path / "letter.odt"
    impress.new("swriter")
    document = impress._documents(impress._connect())[0]
    document.storeAsURL(letter.as_uri(), ())
    before = letter.read_bytes()
    document.Text.setString("Something new")
    impress.save(letter)
    assert wait_for(lambda: not document.isModified(), 5)
    assert letter.read_bytes() != before
    with pytest.raises(ImpressError, match="doesn't have that file open"):
        impress.save(tmp_path / "another.odt")


def test_jumping_and_the_black_screen(impress, deck):
    impress.open(deck)
    impress.go_to(3)
    wait_for_slide(impress, 2)
    assert impress.skip(-2) == 1
    wait_for_slide(impress, 0)
    assert impress.skip(2) == 3
    wait_for_slide(impress, 2)
    with pytest.raises(ImpressError, match="There is only 1 slide after this one"):
        impress.skip(2)
    with pytest.raises(ImpressError, match="There are only 2 slides before this one"):
        impress.skip(-3)
    with pytest.raises(ImpressError, match="There is no slide 9. The last one is slide 4"):
        impress.go_to(9)
    show = impress._running_show().getController()
    impress.blank()
    assert show.isPaused()
    impress.resume()
    assert not show.isPaused()
    wait_for_slide(impress, 2)
    impress.blank()
    impress.next()  # moving on also brings the picture back
    wait_for_slide(impress, 3)
    assert not show.isPaused()


def test_what_can_be_read_aloud(impress, deck):
    impress.open(deck)
    impress.go_to(2)
    wait_for_slide(impress, 1)
    shown = impress.text()
    impress.end()
    time.sleep(0.5)
    view = impress._connect().getCurrentFrame().Controller
    assert "\n".join(filter(None, _all_text(view.Model.DrawPages.getByIndex(1)))) == shown
    assert impress.text() == "\n".join(filter(None, _all_text(view.CurrentPage)))

    impress.new("swriter")
    time.sleep(1)
    writer = impress._connect().getCurrentFrame().Controller
    writer.Model.Text.setString("The first line.\rThe second line.\rThe third line.")
    place = writer.Model.Text.createTextCursor()
    place.gotoStart(False)
    writer.getViewCursor().gotoRange(place, False)
    assert impress.text() == "The first line.\nThe second line.\nThe third line."
    place.gotoNextParagraph(False)
    place.goRight(4, False)
    writer.getViewCursor().gotoRange(place, False)
    assert impress.text() == "The second line.\nThe third line."

    impress.new("scalc")
    time.sleep(1)
    calc = impress._connect().getCurrentFrame().Controller
    sheet = calc.Model.Sheets.getByIndex(0)
    sheet.getCellRangeByName("A1:B2").setDataArray((("Ana", 90.0), ("Ben", "")))
    calc.select(sheet.getCellRangeByName("A1:B2"))
    assert impress.text() == "Ana, 90.0\nBen"


def _all_text(page):
    return [getattr(page.getByIndex(i), "String", "") for i in range(page.getCount())]


def test_a_slide_is_found_by_what_is_written_on_it(impress, deck):
    slides = Slides(impress)
    with pytest.raises(ImpressError, match="No slideshow is running"):
        slides.do("find", "chlorophyll")
    impress.open(deck)
    wait_for_slide(impress, 0)
    assert slides.do("find", "chlorophyll") == "Slide 3."
    wait_for_slide(impress, 2)
    assert slides.do("next", None).startswith("What plants make. Sugar for energy.")
    show = impress._running_show().getController()
    second, page = show.getSlideByIndex(1), show.getSlideByIndex(0).getNotesPage()
    second.Visible = False  # hidden, so "next slide" skips it from the next start on
    impress.end()
    assert wait_for(lambda: not impress._presented(impress._connect()), 5)
    impress.open(deck)
    wait_for_slide(impress, 0)
    assert slides.do("next", None).startswith("What happens.")
    with pytest.raises(ActionError, match="no notes"):
        slides.notes()
    for i in range(page.getCount()):
        if page.getByIndex(i).getShapeType() == impress_module._NOTES_SHAPE:
            page.getByIndex(i).String = "Show the leaf.\nAsk Ben."
    assert slides.notes() == "Show the leaf.\nAsk Ben."
    impress.last()
    wait_for_slide(impress, 3)
    with pytest.raises(ActionError, match="last slide"):
        slides.do("next", None)


def test_the_slides_for_a_quiz(impress, deck):
    with pytest.raises(ImpressError, match="No presentation is open"):
        impress.presentation()
    impress.open(deck)
    wait_for_slide(impress, 0)
    slides = impress.presentation()  # while the slideshow runs
    assert [number for number, _ in slides] == [1, 2, 3, 4]
    assert "chlorophyll" in slides[2][1].text.lower() and slides[2][1].title
    impress._running_show().getController().getSlideByIndex(1).Visible = False
    impress.end()
    assert wait_for(lambda: not impress._presented(impress._connect()), 5)
    assert [number for number, _ in impress.presentation()] == [1, 3, 4]  # not the hidden one
    impress.new("simpress")
    assert [slide.text for _, slide in impress.presentation()] == [""]  # the one in use
    impress.new("swriter")
    with pytest.raises(ImpressError, match="Click on the one you mean"):
        impress.presentation()


def test_office_commands(impress, deck):
    impress.open(deck)
    impress.end()
    time.sleep(0.5)
    view = impress._connect().getCurrentFrame().Controller
    page, commands = view.CurrentPage, office_commands()

    def do(name, number=None):
        impress.do(commands[name], number)
        time.sleep(0.4)

    title = page.getByIndex(0)
    view.select(title)
    do("Bold")
    do("FontHeight?FontHeight.Height:float={number}", 44)
    assert (title.CharWeight, title.CharHeight) == (150, 44)
    with pytest.raises(ImpressError, match="isn't possible right now"):
        do("Crop")  # that needs a picture

    shapes = page.Count
    do("SymbolShapes.heart")
    assert page.Count == shapes + 1
    do("InsertTable?Columns:long=3&Rows:long=3")
    do("InsertRowsAfter")  # was impossible after drawing, until the pointer came back
    assert page.getByIndex(page.Count - 1).Model.RowCount == 4

    def is_ruler_shown():
        url, dispatcher = impress._find_command(view.Frame, ".uno:ShowRuler")
        return state_of(dispatcher, url).State

    for wanted in ("off", "off", "on"):
        do(f"ShowRuler={wanted}")
        assert is_ruler_shown() is (wanted == "on")


def test_writer_and_calc_commands(impress):
    commands = office_commands()

    def do(name, number=None):
        impress.do(commands[name], number)
        time.sleep(0.3)

    def new(kind):
        impress.new(kind)  # starts LibreOffice if needed
        time.sleep(1)
        return impress._connect().getCurrentFrame().Controller

    writer = new("swriter")
    writer.Model.Text.setString("Plants need water.")
    writer.ViewCursor.gotoStart(False)
    do("StyleApply?Style:string=Heading%201&FamilyName:string=ParagraphStyles")
    assert writer.ViewCursor.ParaStyleName == "Heading 1"
    do("SelectWord")
    assert writer.ViewCursor.String == "Plants"
    do("InsertTable?Columns:short={number}&Rows:short=3", 4)
    assert writer.Model.TextTables.getByIndex(0).Columns.Count == 4
    with pytest.raises(ImpressError, match="isn't possible right now"):
        do("SortAscending")  # that needs a spreadsheet

    calc = new("scalc")
    sheet = calc.ActiveSheet
    for row, grade in enumerate((80, 95, 86)):
        sheet.getCellByPosition(0, row).Value = grade
    calc.select(sheet.getCellRangeByName("A1:A4"))
    do("AutoSum?Function:string=average")
    assert sheet.getCellByPosition(0, 3).Value == 87
    calc.select(sheet.getCellRangeByName("A1:A3"))
    do("SortDescending")
    assert [sheet.getCellByPosition(0, row).Value for row in range(3)] == [95, 86, 80]
    calc.Model.Sheets.insertNewByName("Second", 1)
    do("JumpToTable?Nr:long={number}", 2)
    assert calc.ActiveSheet.Name == "Second"


def test_libreoffice_knows_every_command_on_the_list(impress, deck):
    impress.open(deck)
    impress.end()
    time.sleep(1)
    frames = [impress._connect().getCurrentFrame()]
    for kind in ("swriter", "scalc"):
        impress.new(kind)
        time.sleep(1)
        frames.append(impress._connect().getCurrentFrame())
    steps = {step for command in office_commands().values() for step in command.steps(2)}
    unknown = [step for step in steps if not any(impress._find_command(f, step)[1] for f in frames)]
    assert unknown == []


def test_it_is_started_again_if_it_ends_while_it_starts(impress, deck):
    first = f"soffice.bin.*name={impress._pipe};urp"
    killer = threading.Thread(
        target=wait_for, args=(lambda: run_tool("pkill", "-9", "-f", first) is not None, 10)
    )
    killer.start()
    impress.open(deck)
    killer.join()
    wait_for_slide(impress, 0)


def test_a_frozen_libreoffice_does_not_freeze_the_assistant(impress, deck):
    impress.open(deck)
    wait_for_slide(impress, 0)
    office = int(run_tool("pgrep", "-f", f"soffice.bin.*name={impress._pipe};urp"))
    os.kill(office, signal.SIGSTOP)
    try:
        started = time.monotonic()
        with pytest.raises(ImpressError, match="isn't answering"):
            impress.next()
        assert time.monotonic() - started < 12
    finally:
        os.kill(office, signal.SIGCONT)
    wait_for_slide(impress, 1)  # What was asked for still happens, and so does the next command.
    impress.next()
    wait_for_slide(impress, 2)


def test_what_it_cannot_show_is_not_named(impress, tmp_path):
    path = tmp_path / "secret plans.pptx"
    path.write_text("These are only words.")
    with pytest.raises(ImpressError) as error:
        impress.open(path)
    assert str(error.value) == "That file is not a presentation."


def test_a_question_from_libreoffice_does_not_hold_up_the_assistant(
    impress, deck, tmp_path, monkeypatch
):
    impress.open(deck)
    wait_for_slide(impress, 0)
    in_use = shutil.copy(deck, tmp_path / "in use.pptx")
    (tmp_path / ".~lock.in use.pptx#").write_text(",ana,school,27.12.2026 08:00,file:///x;")
    # It asks whether to open a copy. The usual limits are longer.
    monkeypatch.setattr(impress_module, "_aside", lambda action, _: _aside(action, 3))
    with pytest.raises(ImpressError, match="It may be asking you something"):
        impress.open(in_use)
    with pytest.raises(ImpressError, match="It may be asking you something"):
        impress.next()


def test_a_window_that_waits_does_not_hold_up_the_assistant(impress, deck):
    impress.open(deck)
    impress.end()
    time.sleep(0.5)
    started = time.monotonic()
    impress.do(office_commands()["SaveAs"])
    assert time.monotonic() - started < 3
    impress.do(office_commands()["ShowRuler=off"])
