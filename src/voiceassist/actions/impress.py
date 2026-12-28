"""Controls LibreOffice Impress through its own API (UNO), not simulated key presses.

The connection is a named pipe that belongs to the current user, so nothing is exposed
to the network.
"""

import contextlib
import functools
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from voiceassist.actions.office import OfficeCommand
from voiceassist.actions.slides import SlideText
from voiceassist.system import is_same_file, run_tool, wait_for

_PIPE = "voiceassist"
_SYSTEM_PACKAGES = "/usr/lib/python3/dist-packages"
_START_SECONDS = 40
_HANDOVER_SECONDS = 5  # until a LibreOffice that is already open lets us in
_SHOW_SECONDS = 15
_COMMAND_SECONDS = 1.5
_ANSWER_SECONDS = 10  # for everything that LibreOffice does at once
_OPEN_SECONDS = 30  # It may have to start first, and some presentations are large.
_CTRL = 8192  # The key that makes LibreOffice draw a shape at once.
_BLACK = 0
_POINTER = ".uno:SelectObject"
_SAVE = ".uno:Save"
# For example for the password of a file, or whether to repair a damaged one.
_NO_ANSWER = "LibreOffice isn't answering. It may be asking you something."
_NOT_OPENED = "LibreOffice couldn't open that file."  # Never with its name, which may be private.
_NO_PRESENTATION = "No presentation is open in LibreOffice."
_TITLE_SHAPE = "com.sun.star.presentation.TitleTextShape"
_NOTES_SHAPE = "com.sun.star.presentation.NotesShape"

_turn = threading.Lock()  # UNO for Python can crash when two threads use it at the same time.


class ImpressError(RuntimeError):
    """The slideshow could not be controlled. The message is spoken to the user."""


def load_uno() -> Any:
    """Import LibreOffice's Python bridge, which apt installs outside this environment."""
    if _SYSTEM_PACKAGES not in sys.path:
        sys.path.append(_SYSTEM_PACKAGES)  # Last, so project packages always win.
    try:
        import uno
    except ImportError:
        raise ImpressError(
            "LibreOffice's Python support is missing. Install python3-uno."
        ) from None
    return uno


def _within(seconds: float) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """While LibreOffice is frozen or waits for an answer, a call to it doesn't return. This gives
    up after a while, so that the assistant doesn't wait with it. The call itself goes on, and what
    comes after it has to wait for its turn. If that takes too long, it isn't done at all."""

    def limit(method: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(method)
        def limited(*arguments: Any) -> Any:
            def take_turn() -> Any:
                if not _turn.acquire(timeout=seconds):
                    raise ImpressError(_NO_ANSWER)
                try:
                    return method(*arguments)
                finally:
                    _turn.release()

            done = _aside(take_turn, seconds)
            if not done:
                raise ImpressError(_NO_ANSWER)
            return done[0]

        return limited

    return limit


class ImpressController:
    def __init__(self, extra_arguments: Sequence[str] = (), pipe: str = _PIPE) -> None:
        self._extra_arguments = list(extra_arguments)
        self._pipe = pipe

    @_within(_OPEN_SECONDS)
    def open(self, path: Path) -> None:
        """Open the file and start its slideshow from the first slide."""
        uno = load_uno()
        desktop = self._desktop(start=True)
        try:
            document = self._find_open(desktop, path)
            if document is None:
                url = uno.systemPathToFileUrl(str(path))
                document = desktop.loadComponentFromURL(url, "_blank", 0, ())
            if document is None:
                raise ImpressError(_NOT_OPENED)
            if not hasattr(document, "Presentation"):
                raise ImpressError("That file is not a presentation.")
            show = document.Presentation
            if show.isRunning():
                return
            show.start()
            if not wait_for(show.getController, _SHOW_SECONDS):
                raise ImpressError("The slideshow didn't start.")
        except ImpressError:
            raise
        except Exception as error:
            raise ImpressError(_NOT_OPENED) from error

    @_within(_OPEN_SECONDS)
    def new(self, kind: str) -> None:
        """Start an empty document. `kind` is LibreOffice's own name for it, such as "swriter"."""
        desktop = self._desktop(start=True)
        try:
            desktop.loadComponentFromURL(f"private:factory/{kind}", "_blank", 0, ())
        except Exception as error:
            raise ImpressError("LibreOffice couldn't start a new document.") from error

    def next(self) -> None:
        def move(show: Any) -> None:
            if show.getCurrentSlideIndex() >= show.getSlideCount() - 1:
                raise ImpressError("This is the last slide.")
            show.gotoNextSlide()

        self._control(move)

    def previous(self) -> None:
        def move(show: Any) -> None:
            if show.getCurrentSlideIndex() <= 0:
                raise ImpressError("This is the first slide.")
            show.gotoPreviousSlide()

        self._control(move)

    def first(self) -> None:
        self._control(lambda show: show.gotoFirstSlide())

    def last(self) -> None:
        self._control(lambda show: show.gotoLastSlide())

    def go_to(self, number: int) -> None:
        def move(show: Any) -> None:
            count = show.getSlideCount()
            if not 1 <= number <= count:
                raise ImpressError(f"There is no slide {number}. The last one is slide {count}.")
            show.gotoSlideIndex(number - 1)

        self._control(move)

    def skip(self, slides: int) -> int:
        """Move several slides, or back if negative. Returns the number of the slide it shows."""

        def move(show: Any) -> int:
            before = show.getCurrentSlideIndex()
            after = show.getSlideCount() - 1 - before
            if -slides > before:
                raise ImpressError(_too_few(before, "before") or "This is the first slide.")
            if slides > after:
                raise ImpressError(_too_few(after, "after") or "This is the last slide.")
            index = before + slides
            show.gotoSlideIndex(index)
            return index + 1

        return self._control(move)

    def blank(self) -> None:
        self._control(lambda show: show.blankScreen(_BLACK))

    def resume(self) -> None:
        self._control(lambda show: show.resume())

    @_within(_ANSWER_SECONDS)
    def do(self, command: OfficeCommand, number: int | None = None) -> None:
        """Run a command from the hand-checked list in the LibreOffice window used last."""
        desktop = self._desktop(start=_is_office_open())
        if desktop is None:
            raise ImpressError("LibreOffice isn't open.")
        try:
            frame = desktop.getCurrentFrame()
            for step in command.steps(number):
                if not self._run_step(frame, step, command):
                    return
            if command.drawn_at_once:
                # Drawing leaves the drawing tool on, which switches off all table commands.
                self._run_step(frame, _POINTER)
        except ImpressError:
            raise
        except Exception as error:
            raise ImpressError("I lost contact with LibreOffice.") from error

    def _run_step(self, frame: Any, name: str, command: OfficeCommand | None = None) -> bool:
        """Returns False if there is nothing to do, because it is as wanted already."""
        url, dispatcher = self._find_command(frame, name)
        state = _state_of(dispatcher, url) if dispatcher else None
        if state is None or not state.IsEnabled:
            raise ImpressError("That isn't possible right now.")
        if command and command.wanted is not None and state.State is command.wanted:
            return False
        options = _options(KeyModifier=_CTRL) if command and command.drawn_at_once else ()
        # Some commands only return when the window they opened is closed. Don't wait for that.
        _aside(lambda: dispatcher.dispatch(url, options), _COMMAND_SECONDS)
        return True

    def _find_command(self, frame: Any, name: str) -> tuple[Any, Any]:
        """The parsed address of a command and what carries it out, if it exists there."""
        remote = self._context()
        if frame is None or remote is None:
            return None, None
        url = load_uno().createUnoStruct("com.sun.star.util.URL")
        url.Complete = name
        _, url = remote.ServiceManager.createInstanceWithContext(
            "com.sun.star.util.URLTransformer", remote
        ).parseStrict(url)
        return url, frame.queryDispatch(url, "", 0)

    @_within(_ANSWER_SECONDS)
    def text(self) -> str:
        """What the slide says that is shown, the selected cells, or a document from its cursor."""
        with contextlib.suppress(ImpressError):
            return _slide_text(self._running_show().getController().getCurrentSlide())
        desktop = self._desktop(start=_is_office_open())
        if desktop is None:
            raise ImpressError("LibreOffice isn't open.")
        try:
            controller = desktop.getCurrentFrame().getController()
            if page := getattr(controller, "CurrentPage", None):
                return _slide_text(page)
            if hasattr(controller, "getViewCursor"):
                place = controller.getViewCursor()
                cursor = place.getText().createTextCursorByRange(place.getStart())
                cursor.gotoStartOfParagraph(False)
                cursor.gotoEnd(True)
                return cursor.getString()
            cells = controller.getSelection()
            rows = cells.getDataArray() if hasattr(cells, "getDataArray") else ()
            return "\n".join(", ".join(str(cell) for cell in row if cell != "") for row in rows)
        except Exception as error:
            raise ImpressError("I can't read that in LibreOffice.") from error

    def slides(self) -> tuple[int, list[SlideText]]:
        """The index of the slide that is shown, and what is written on all of them."""

        def read(show: Any) -> tuple[int, list[SlideText]]:
            pages = [show.getSlideByIndex(i) for i in range(show.getSlideCount())]
            return show.getCurrentSlideIndex(), [_read_slide(page) for page in pages]

        return self._control(read)

    def slide(self, is_next: bool) -> SlideText | None:
        """What is written on the slide that is shown, or on the next one that is not hidden. None
        if there is no such slide."""

        def read(show: Any) -> SlideText | None:
            index = show.getNextSlideIndex() if is_next else show.getCurrentSlideIndex()
            return _read_slide(show.getSlideByIndex(index)) if index >= 0 else None

        return self._control(read)

    @_within(_ANSWER_SECONDS)
    def presentation(self) -> list[tuple[int, SlideText]]:
        """The number of each slide that is not hidden, and what is written on it. It takes the
        presentation that is shown, or else the one in use, or else the only one."""
        desktop = self._desktop(start=_is_office_open())
        if desktop is None:
            raise ImpressError(_NO_PRESENTATION)
        try:
            opened = [d for d in self._documents(desktop) if _is_presentation(d)]
            current = desktop.getCurrentComponent()
            document = self._presented(desktop) or next((d for d in opened if d == current), None)
            if document is None and len(opened) > 1:
                raise ImpressError("Several presentations are open. Click on the one you mean.")
            if document is None and not opened:
                raise ImpressError(_NO_PRESENTATION)
            pages = (document or opened[0]).getDrawPages()
            slides = enumerate((pages.getByIndex(i) for i in range(pages.getCount())), start=1)
            return [(number, _read_slide(page)) for number, page in slides if page.Visible]
        except ImpressError:
            raise
        except Exception as error:
            raise ImpressError("I can't read the slides in LibreOffice.") from error

    @_within(_ANSWER_SECONDS)
    def titles(self, path: Path | None, end_show: bool) -> list[str]:
        """What the windows with this file are called, or without a path, those with the file that
        is presented. While its slideshow runs, LibreOffice doesn't close it."""
        desktop = self._desktop(start=_is_office_open())
        if desktop is None:
            return []
        try:
            document = self._find_open(desktop, path) if path else self._presented(desktop)
            if document is None:
                return []
            show = getattr(document, "Presentation", None)
            if end_show and show is not None and show.isRunning():
                show.end()
                wait_for(lambda: not show.isRunning(), _SHOW_SECONDS)
            titles, views = [], document.getControllers()
            while views.hasMoreElements():
                titles.append(views.nextElement().getFrame().getTitle())
            return titles
        except Exception as error:
            raise ImpressError("I lost contact with LibreOffice.") from error

    @_within(_ANSWER_SECONDS)
    def save(self, path: Path) -> None:
        """Like Ctrl+S. LibreOffice may ask in which format."""
        desktop = self._desktop(start=_is_office_open())
        document = desktop and self._find_open(desktop, path)
        if not document:
            raise ImpressError("LibreOffice doesn't have that file open.")
        self._run_step(document.getCurrentController().getFrame(), _SAVE)

    @_within(_ANSWER_SECONDS)
    def end(self) -> None:
        show = self._running_show()
        try:
            show.end()
        except Exception as error:
            raise ImpressError("I couldn't end the slideshow.") from error

    @_within(_ANSWER_SECONDS)
    def slide_index(self) -> int:
        """Current slide, counting from 0."""
        return self._running_show().getController().getCurrentSlideIndex()

    @_within(_ANSWER_SECONDS)
    def _control(self, move: Callable[[Any], Any]) -> Any:
        show = self._running_show()
        try:
            return move(show.getController())
        except ImpressError:
            raise
        except Exception as error:
            raise ImpressError("I lost contact with the slideshow.") from error

    def _running_show(self) -> Any:
        desktop = self._desktop(start=False)
        if desktop is not None:
            try:
                if document := self._presented(desktop):
                    return document.Presentation
            except Exception as error:
                raise ImpressError("I lost contact with LibreOffice.") from error
        raise ImpressError("No slideshow is running.")

    def _presented(self, desktop: Any) -> Any:
        """The document whose slideshow is running."""
        for document in self._documents(desktop):
            show = getattr(document, "Presentation", None)
            if show is not None and show.isRunning() and show.getController():
                return document
        return None

    def _desktop(self, start: bool) -> Any:
        """Connect fresh every time, so closing LibreOffice never leaves a dead link."""
        desktop = self._connect()
        if desktop is not None or not start:
            return desktop
        program = shutil.which("soffice")
        if program is None:
            raise ImpressError("LibreOffice is not installed.")
        deadline = time.monotonic() + _START_SECONDS
        while (left := deadline - time.monotonic()) > 0:
            # Now and then LibreOffice ends while it starts. Another try does no harm.
            if desktop := self._start(program, left):
                return desktop
        raise ImpressError("LibreOffice didn't respond.")

    def _start(self, program: str, seconds: float) -> Any:
        """Start LibreOffice and wait for it. If it is already open, that copy gets the option, and
        this one ends at once."""
        launcher = subprocess.Popen(  # noqa: S603 - fixed program and arguments, no shell
            [
                program,
                "--norestore",
                "--nologo",
                f"--accept=pipe,name={self._pipe};urp;",
                *self._extra_arguments,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        wait_for(lambda: self._connect() or launcher.poll() is not None, seconds)
        return wait_for(self._connect, _HANDOVER_SECONDS)

    def _connect(self) -> Any:
        remote = self._context()
        return remote and remote.ServiceManager.createInstanceWithContext(
            "com.sun.star.frame.Desktop", remote
        )

    def _context(self) -> Any:
        """The running LibreOffice, or None."""
        uno = load_uno()
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", local
        )
        try:
            return resolver.resolve(f"uno:pipe,name={self._pipe};urp;StarOffice.ComponentContext")
        except Exception:  # UNO raises its own types when nothing is listening yet
            return None

    @staticmethod
    def _documents(desktop: Any) -> list[Any]:
        documents = []
        items = desktop.Components.createEnumeration()
        while items.hasMoreElements():
            item = items.nextElement()
            if hasattr(item, "getURL"):  # The list also holds helper windows.
                documents.append(item)
        return documents

    def _find_open(self, desktop: Any, path: Path) -> Any:
        for document in self._documents(desktop):
            url = getattr(document, "URL", "")
            if url.startswith("file:") and is_same_file(load_uno().fileUrlToSystemPath(url), path):
                return document
        return None


def _is_presentation(document: Any) -> bool:
    return document.supportsService("com.sun.star.presentation.PresentationDocument")


def _slide_text(page: Any) -> str:
    """Everything that is written on a slide, from top to bottom."""
    shapes = [page.getByIndex(i) for i in range(page.getCount())]
    shapes.sort(key=lambda shape: (shape.getPosition().Y, shape.getPosition().X))
    texts = [
        _slide_text(shape) if hasattr(shape, "getByIndex") else getattr(shape, "String", "")
        for shape in shapes
    ]
    return "\n".join(filter(None, texts))


def _read_slide(page: Any) -> SlideText:
    title = _text_of_shape(page, _TITLE_SHAPE)
    return SlideText(title, _slide_text(page), _text_of_shape(page.getNotesPage(), _NOTES_SHAPE))


def _text_of_shape(page: Any, kind: str) -> str:
    shapes = (page.getByIndex(i) for i in range(page.getCount()))
    return next((shape.String for shape in shapes if shape.getShapeType() == kind), "")


def _too_few(slides: int, where: str) -> str:
    if slides == 0:
        return ""
    amount = "is only 1 slide" if slides == 1 else f"are only {slides} slides"
    return f"There {amount} {where} this one."


def _is_office_open() -> bool:
    return run_tool("pgrep", "-u", str(os.getuid()), "-x", "soffice.bin") is not None


def _options(**values: Any) -> tuple[Any, ...]:
    from com.sun.star.beans import PropertyValue

    return tuple(PropertyValue(name, 0, value, 0) for name, value in values.items())


def _state_of(dispatcher: Any, url: Any) -> Any:
    """Whether a command can be used now (IsEnabled) and what it is set to (State)."""
    import unohelper
    from com.sun.star.frame import XStatusListener

    class Listener(unohelper.Base, XStatusListener):
        event = None

        def statusChanged(self, event: Any) -> None:  # noqa: N802 - LibreOffice's name
            self.event = event

        def disposing(self, _source: Any) -> None:
            pass

    listener = Listener()
    dispatcher.addStatusListener(listener, url)  # Answers before it returns.
    dispatcher.removeStatusListener(listener, url)
    return listener.event


def _aside(action: Callable[[], Any], seconds: float) -> list[Any]:
    """Do this on a thread of its own, but only wait so long. Returns [the result], or [] if it
    takes longer."""
    results: list[Any] = []
    problems: list[Exception] = []

    def work() -> None:
        try:
            results.append(action())
        except Exception as error:
            problems.append(error)

    thread = threading.Thread(target=work, name="libreoffice", daemon=True)
    thread.start()
    thread.join(seconds)
    if problems:
        raise problems[0]
    return results
