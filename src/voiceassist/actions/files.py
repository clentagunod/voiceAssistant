"""Files, folders and websites that are opened by their number.

Nobody hears or sees a name: not in a reply, not in the history, and the AI model never gets it.
The names are only on the Files page.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from voiceassist.actions.apps import installed_apps, open_app
from voiceassist.actions.errors import ActionError
from voiceassist.storage.shelf import Shelf
from voiceassist.system import start_program

FILES = "file"  # the shelf in the database
TO_EDIT = "edit"
FOLDER, WEBSITE, WEB_PAGE, OTHER = "folder", "website", "web page", "file"
# What opens in a viewer or in LibreOffice. Scripts and launchers are left out on purpose, because
# the desktop may run those instead of showing them.
KINDS = {
    "presentation": "odp otp fodp ppt pptx pptm pps ppsx pot potx",
    "text document": "odt ott fodt doc docx docm dot dotx rtf txt md wpd",
    "spreadsheet": "ods ots fods xls xlsx xlsm xlt xltx csv tsv",
    "drawing": "odg otg fodg vsd vsdx pub svg",
    "formula": "odf",
    "database": "odb",
    "PDF": "pdf",
    "e-book": "epub",
    WEB_PAGE: "html htm",
    "picture": "png jpg jpeg gif webp bmp tif tiff",
    "sound": "mp3 wav ogg oga opus flac m4a aac",
    "video": "mp4 m4v mkv webm avi mov mpg mpeg wmv",
}
KIND_OF = {f".{suffix}": kind for kind, suffixes in KINDS.items() for suffix in suffixes.split()}


@dataclass(frozen=True)
class NumberedFile:
    place: str  # a path, or the address of a website
    opens: str = ""  # "" as usual, "edit" for a presentation, or the id of an app

    @property
    def path(self) -> Path:
        return Path(self.place)

    @property
    def kind(self) -> str:
        """What it is, in words that say nothing about its contents."""
        if is_url(self.place):
            return WEBSITE
        if self.path.is_dir():
            return FOLDER
        # Look at the real file too, so a link named "notes.pdf" cannot point at a script.
        kinds = {KIND_OF.get(p.suffix.lower(), OTHER) for p in (self.path, self.path.resolve())}
        return kinds.pop() if len(kinds) == 1 else OTHER

    @property
    def is_there(self) -> bool:
        return is_url(self.place) or self.path.exists()


def is_url(text: str) -> bool:
    try:
        parts = urlsplit(text)
        return parts.scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        return False


class Files:
    """Opens what is on the Files page."""

    def __init__(
        self,
        shelf: Shelf[NumberedFile],
        show_slides: Callable[[Path], None],
        open_site: Callable[[str], None],
    ) -> None:
        self._shelf = shelf
        self._show_slides = show_slides
        self._open_site = open_site

    def open(self, number: int) -> str:
        file = self.get(number)
        if not file.is_there:
            raise ActionError(f"I can't find file {number} any more. Choose it again on Files.")
        if file.kind == OTHER and not file.opens:
            raise ActionError(f"I don't know that kind of file. Choose an app for file {number}.")
        self.show(file, f"file {number}")
        return f"Opening file {number}."

    def show(self, file: NumberedFile, called: str) -> None:
        """Open it with what fits. `called` is what a problem says instead of its name."""
        if file.kind == "presentation" and not file.opens:
            self._show_slides(file.path.resolve())
        elif file.opens not in ("", TO_EDIT):
            self._open_with(file, called)
        elif file.kind == WEBSITE:
            self._open_site(file.place)
        elif file.kind == WEB_PAGE:
            self._open_site(file.path.resolve().as_uri())
        else:
            desktop_open(str(file.path.resolve()))

    def add(self, file: NumberedFile) -> int:
        """Give it a number, or return the one that it has already."""
        known = (entry.number for entry in self._shelf.all() if entry.value.place == file.place)
        return next(known, 0) or self._shelf.add(file)

    def places(self) -> set[str]:
        return {entry.value.place for entry in self._shelf.all()}

    def folders(self) -> list[Path]:
        return [e.value.path for e in self._shelf.all() if e.value.kind == FOLDER]

    def about(self, number: int) -> str:
        kind = self.get(number).kind
        if kind == OTHER:
            return f"File {number} is there, but I don't know that kind of file."
        return f"File {number} is {'an' if kind[0] in 'aeiou' else 'a'} {kind}."

    def count(self) -> str:
        numbers = [entry.number for entry in self._shelf.all()]
        if not numbers:
            return "There are no files yet. Add them on the Files page."
        if numbers == [1]:
            return "There is one file, number 1."
        if numbers == [*range(1, len(numbers) + 1)]:
            return f"There are {len(numbers)} files, from number 1 to {numbers[-1]}."
        return f"There are {len(numbers)} files: number {', '.join(map(str, numbers))}."

    def get(self, number: int) -> NumberedFile:
        file = self._shelf.get(number)
        if file is None:
            raise ActionError(f"There is no file {number}.")
        return file

    def _open_with(self, file: NumberedFile, called: str) -> None:
        app = installed_apps().get(file.opens)
        if app is None:
            raise ActionError(f"The app for {called} isn't installed any more.")
        try:
            open_app(app, file.place)
        except OSError:
            raise ActionError(f"I couldn't open {called}.") from None


def desktop_open(target: str) -> None:
    """Open a path or an address with whatever the desktop uses for it."""
    try:
        start_program("/usr/bin/xdg-open", target)
    except OSError:
        raise ActionError("I couldn't open that on this computer.") from None
