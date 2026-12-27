"""Sorts the loose files in Downloads into folders by their kind, and can put them all back.

Nothing is ever deleted or overwritten. Files with a number on the Files page stay where they are,
because otherwise the number would lead nowhere.
"""

import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.files import KINDS
from voiceassist.storage.shelf import Shelf

TIDIED = "tidied"  # the shelf in the database
_FOLDERS = {
    "presentation": "Presentations",
    "text document": "Documents",
    "spreadsheet": "Spreadsheets",
    "PDF": "PDFs",
    "picture": "Pictures",
    "sound": "Sounds",
    "video": "Videos",
    "e-book": "E-books",
}
_MORE_FOLDERS = {
    "Archives": "zip rar 7z tar gz tgz xz bz2 zst",
    "Programs": "deb rpm appimage exe msi run sh iso apk flatpakref",
}
_FOLDER_OF = {
    f".{end}": folder
    for folder, ends in (
        *((_FOLDERS.get(kind, "Documents"), ends) for kind, ends in KINDS.items()),
        *_MORE_FOLDERS.items(),
    )
    for end in ends.split()
}
_OTHERS = "Other files"
_UNFINISHED = (".part", ".crdownload", ".tmp", ".download", ".partial")
_STILL_COMING = 60  # seconds. A file that is this new may still be downloading.


@dataclass(frozen=True)
class Tidying:
    """One time that it was done, to put everything back."""

    moves: list[list[str]]  # from where, and to where
    new_folders: list[str]


class Tidier:
    def __init__(
        self,
        shelf: Shelf[Tidying],
        downloads: Callable[[], Path],
        numbered: Callable[[], set[str]],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._shelf = shelf
        self._downloads = downloads
        self._numbered = numbered
        self._clock = clock
        self.was_just_done = False  # Then a plain "undo" means this.

    def do(self, what: str) -> str:
        return self.put_back() if what == "undo" else self.ask()

    def ask(self) -> str:
        count = len(self._loose())
        if not count:
            return "Your Downloads folder is already tidy."
        files = "is one loose file" if count == 1 else f"are {count} loose files"
        question = f"There {files} in your Downloads folder. Shall I sort by type, into folders?"
        raise NeedsYes(question, self.tidy)

    def tidy(self) -> str:
        folder = self._downloads()
        moves: list[tuple[Path, Path]] = []
        taken: set[Path] = set()
        for path in self._loose():
            target = _free(folder / _FOLDER_OF.get(path.suffix.lower(), _OTHERS) / path.name, taken)
            taken.add(target)
            moves.append((path, target))
        folders = {target.parent for _, target in moves}
        new = [str(place) for place in folders if not place.exists()]
        # Saved before anything moves, so that it can be undone whatever happens.
        self._shelf.put(1, Tidying([[str(a), str(b)] for a, b in moves], new))
        for place in folders:
            with contextlib.suppress(OSError):  # such as a file with that name
                place.mkdir(exist_ok=True)
        filled = [target.parent for path, target in moves if _move(path, target)]
        if not filled:
            raise ActionError("I couldn't move the files.")
        self.was_just_done = True
        count = len(set(filled))
        where = "one folder" if count == 1 else f"{count} folders"
        return f"Sorted {_files(len(filled))} into {where}. “Put them back” undoes it."

    def put_back(self) -> str:
        self.was_just_done = False
        last = self._shelf.get(1)
        if last is None:
            raise ActionError("There is nothing to put back.")
        count = sum(_move(Path(target), Path(path)) for path, target in last.moves)
        for place in map(Path, last.new_folders):
            if place.is_dir() and not any(place.iterdir()):
                place.rmdir()
        self._shelf.clear()
        missing = len(last.moves) - count
        note = f" {missing} had been moved or changed meanwhile." if missing else ""
        return f"Put {_files(count)} back.{note}"

    def _loose(self) -> list[Path]:
        folder, numbered = self._downloads(), self._numbered()
        if folder == Path.home():  # as the desktop says if there is no such folder
            raise ActionError("I can't find your Downloads folder.")
        everything = {path.name for path in folder.iterdir()}

        def is_loose(path: Path) -> bool:
            is_coming = path.suffix.lower() in _UNFINISHED or any(
                path.name + end in everything for end in _UNFINISHED
            )
            return (
                path.is_file()
                and not path.is_symlink()
                and not path.name.startswith(".")
                and not is_coming
                and str(path) not in numbered
                and self._clock() - path.stat().st_mtime > _STILL_COMING
            )

        return sorted(filter(is_loose, folder.iterdir()))


def _free(path: Path, taken: set[Path]) -> Path:
    """This path, or "name (2).pdf" if there is one like that already."""
    target, count = path, 2
    while target.exists() or target in taken:
        target, count = path.with_name(f"{path.stem} ({count}){path.suffix}"), count + 1
    return target


def _move(path: Path, target: Path) -> bool:
    """Without replacing anything. False if it is gone, or its place is taken."""
    if not path.is_file() or target.exists():
        return False
    try:
        path.rename(target)
    except OSError:
        return False
    return True


def _files(count: int) -> str:
    return "one file" if count == 1 else f"{count} files"
