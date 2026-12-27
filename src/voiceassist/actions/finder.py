"""Finds files by their kind, age and name, but only in folders that are on the Files page.

Nobody hears a name here either. What was found gets numbers, and the Files page shows the names.
"""

import os
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from rapidfuzz.fuzz import ratio

from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.files import KIND_OF, OTHER, Files, NumberedFile
from voiceassist.core.dates import Span, find_past
from voiceassist.core.numbers import Value
from voiceassist.core.text import SMALL_NUMBERS, sound_key, words
from voiceassist.storage.shelf import Shelf

FOUND = "found"  # the shelf in the database
_MOST_FOUND = 50
_MOST_SECONDS = 5
_NO_FOLDERS = "Tell me first where I may search. Add a folder on the Files page."
_SKIPPED_FOLDERS = {"node_modules", "__pycache__"}
_LIKE_THE_WORD, _LIKE_ITS_SOUND = 80, 90  # from 0 to 100
_SHORTEST_PART = 4  # letters of a word that may also be inside another one, as in "mathquiz"
_KIND_WORDS = {
    "presentation": "presentation presentations powerpoint powerpoints slides slideshow",
    "text document": "document documents doc docs word",
    "PDF": "pdf pdfs document documents",
    "spreadsheet": "spreadsheet spreadsheets excel",
    "picture": "picture pictures photo photos image images",
    "video": "video videos movie movies",
    "sound": "sound sounds audio song songs music",
    "e-book": "ebook ebooks",
    "drawing": "drawing drawings",
}
# What people say around the words that count.
_NEWEST = {"newest", "latest", "last", "new", "recent", "recently"}
_EMPTY_WORDS = (
    _NEWEST
    | {"a", "an", "the", "this", "that", "these", "those", "my", "me", "i", "you", "it", "they"}
    | {"about", "called", "containing", "for", "from", "in", "inside", "named", "name", "of", "on"}
    | {"to", "with", "and", "any", "all", "every", "most", "there", "where", "which"}
    | {"changed", "created", "edited", "made", "opened", "saved", "used", "worked", "wrote"}
    | {"did", "have", "is", "are", "was", "were", "find", "show", "file", "files", "folder"}
)
_NAME_PARTS = re.compile(r"[^\W\d_]+|\d+")
_PLURAL = re.compile(r"(?:ies|(?<=z)zes|(?<=[sxz])es|(?<=[cs]h)es|s)$")


@dataclass
class _Wish:
    """What somebody is looking for."""

    span: Span | None = None
    kinds: set[str] = field(default_factory=set)
    names: list[str] = field(default_factory=list)

    @staticmethod
    def of(text: str, now: datetime) -> "_Wish":
        wish = _Wish()
        wish.span, rest = find_past(text, now)
        for word in words(rest):
            kinds = {kind for kind, called in _KIND_WORDS.items() if word in called.split()}
            if kinds:
                wish.kinds |= kinds
            elif word not in _EMPTY_WORDS:
                wish.names.append(str(SMALL_NUMBERS.get(word, word)))
        return wish

    def fits(self, name: str) -> bool:
        """Whether all the words are in the name of a file, even if they were misheard."""
        parts = _NAME_PARTS.findall(name.casefold())
        return all(any(map(_alike, [word] * len(parts), parts)) for word in self.names)


class Finder:
    def __init__(
        self,
        files: Files,
        shelf: Shelf[NumberedFile],
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._files = files
        self._shelf = shelf
        self._clock = clock

    def find(self, text: str) -> str:
        wish = _Wish.of(text, self._clock())
        if not (wish.span or wish.kinds or wish.names or _NEWEST & set(words(text))):
            raise ActionError("Say what to look for, such as “find my pictures from last week”.")
        folders = self._files.folders()
        if not folders:
            raise ActionError(_NO_FOLDERS)
        began = time.monotonic()
        found = sorted(_search(folders, wish), reverse=True)
        was_cut_short = time.monotonic() - began >= _MOST_SECONDS
        self._shelf.clear()
        for _, path in found[:_MOST_FOUND]:
            self._shelf.add(NumberedFile(path))
        if not found:
            problem = "There are too many files, so I stopped looking." if was_cut_short else ""
            raise ActionError(f"I found no file like that in your folders. {problem}".strip())
        kinds = Counter(KIND_OF[Path(path).suffix.lower()] for _, path in found)
        if len(found) == 1:
            question = f"I found one file, {_some(*next(iter(kinds.items())))}. Shall I open it?"
            raise NeedsYes(question, lambda: self.open(1))
        note = " There may be more, but that took too long." if was_cut_short else ""
        return (
            f"I found {len(found)} files: {_listed(kinds)}. They are on the Files page. "
            f"“Open result 1” opens the newest.{note}"
        )

    def do(self, what: str, number: Value | None) -> str:
        return self.keep(int(number or 0)) if what == "keep" else self.open(int(number or 0))

    def open(self, number: int) -> str:
        file = self._get(number)
        self._files.show(file, f"result {number}")
        return f"Opening result {number}."

    def keep(self, number: int) -> str:
        """Give it a number of its own, for "open file number …"."""
        return f"Result {number} is file {self._files.add(self._get(number))} now."

    def _get(self, number: int) -> NumberedFile:
        file = self._shelf.get(number)
        if file is None:
            raise ActionError(f"There is no result {number}.")
        if not file.is_there or file.kind == OTHER:
            raise ActionError(f"I can't open result {number} any more. Search again.")
        return file


def _search(folders: list[Path], wish: _Wish) -> set[tuple[float, str]]:
    """When it was changed, and its path. A folder may be inside another one, so only once."""
    found = set()
    for path in _files_in(folders):
        kind = KIND_OF.get(os.path.splitext(path.name)[1].lower())
        if not kind or (wish.kinds and kind not in wish.kinds):
            continue
        if not wish.fits(os.path.splitext(path.name)[0]):
            continue
        try:
            changed = path.stat(follow_symlinks=False).st_mtime
        except OSError:
            continue
        if wish.span is None or datetime.fromtimestamp(changed) in wish.span:
            found.add((changed, path.path))
    return found


def _files_in(folders: list[Path]) -> Iterator[os.DirEntry[str]]:
    """All files, without hidden ones and links. It gives up when it takes too long."""
    waiting, deadline = list(map(str, folders)), time.monotonic() + _MOST_SECONDS
    while waiting and time.monotonic() < deadline:
        try:
            with os.scandir(waiting.pop()) as entries:
                for entry in entries:
                    if entry.name.startswith(".") or entry.is_symlink():
                        continue
                    if entry.is_file():
                        yield entry
                    elif entry.is_dir() and entry.name not in _SKIPPED_FOLDERS:
                        waiting.append(entry.path)
        except OSError:  # a folder that may not be read
            continue


def _alike(said: str, part: str) -> bool:
    if said.isdecimal() or part.isdecimal():
        return said.lstrip("0") == part.lstrip("0")
    stem = _PLURAL.sub("", said)
    if part.startswith(stem) or (len(stem) >= _SHORTEST_PART and stem in part):
        return True
    if ratio(said, part) >= _LIKE_THE_WORD:
        return True
    is_long = min(len(said), len(part)) >= _SHORTEST_PART
    return is_long and ratio(sound_key(said), sound_key(part)) >= _LIKE_ITS_SOUND


def _listed(kinds: Counter[str]) -> str:
    """ "2 presentations, 1 PDF and 3 others"."""
    parts = [_some(kind, count, "1") for kind, count in kinds.most_common(3)]
    if others := kinds.total() - sum(count for _, count in kinds.most_common(3)):
        parts.append(f"{others} other{'s' * (others > 1)}")
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _some(kind: str, count: int, one: str = "") -> str:
    if count == 1:
        return f"{one or ('an' if kind[0] in 'aeiou' else 'a')} {kind}"
    return f"{count} {kind}s"
