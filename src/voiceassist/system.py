"""Helpers for working with other programs and files on this computer."""

import os
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

SYSTEM_PYTHON = "/usr/bin/python3"  # for the programs in helpers


def run_tool(*command: str, seconds: float = 5, send: str | None = None) -> str | None:
    """Run a program without a shell. None if it is missing, fails or takes too long.

    `send` goes to its standard input, where no other program can read it."""
    try:
        return subprocess.run(  # noqa: S603 - fixed programs, checked arguments
            command,
            input=send,
            capture_output=True,
            check=True,
            text=True,
            timeout=seconds,
            env={**os.environ, "LC_ALL": "C.UTF-8"},  # The output must not depend on the language.
        ).stdout
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None


def start_program(*command: str) -> None:
    """Start a program without a shell and let it run on. Raises OSError if that fails."""
    subprocess.Popen(  # noqa: S603 - programs from a list or the user, no shell
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd=Path.home(),
    )


def write_whole(path: Path, text: str, is_private: bool = False) -> None:
    """Replace a file in one step, so that a crash cannot leave half of it. If it `is_private`,
    other people on this computer can't read it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        if not is_private:
            os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def is_same_file(path: str, other: Path) -> bool:
    """Also if one of them is a link to the other."""
    try:
        return path == str(other) or os.path.samefile(path, other)
    except (OSError, ValueError):
        return False


def is_started_with(process: int, path: Path) -> bool:
    """Whether a program was given this file or folder when it was started, or has it open."""
    folder = Path("/proc", str(process))
    try:
        begun_in = os.readlink(folder / "cwd")
        given = (folder / "cmdline").read_text(errors="replace").split("\0")
        opened = list((folder / "fd").iterdir())
    except OSError:
        return False  # It has ended, or it belongs to somebody else.
    places = [unquote(urlsplit(g).path) if g.startswith("file://") else g for g in given if g]
    return any(is_same_file(os.path.join(begun_in, place), path) for place in places) or any(
        is_same_file(str(link), path) for link in opened
    )


def wait_for(check: Callable[[], Any], seconds: float) -> Any:
    """Repeat a check until it gives something. None if that takes too long."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.15)
    return None
