"""Downloads and deletes models. This is the only part that uses the internet."""

import contextlib
import hashlib
import http.client
import os
import shutil
import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path

from voiceassist.model_list import MODELS, PARTS, ModelFile

Progress = Callable[[str, int, int], None]

_BLOCK = 1 << 18
_ROOM_TO_SPARE = 200_000_000
_UNPACKED = 3  # An archive and what was in it take up to this many times its size.
_WAIT_SECONDS = 0.2
# One download at a time. Two could need the same file, and would write over each other.
_turn = threading.Lock()


class ModelError(RuntimeError):
    """A model is missing or could not be downloaded."""


class DownloadCancelled(ModelError):
    """Nobody wants it any more."""


def missing_models(folder: Path, *parts: str) -> list[ModelFile]:
    """The files of these parts that are not here. A fast check by size: checksums are verified
    once, at download time."""
    files = dict.fromkeys(file for part in parts for file in PARTS[part])
    return [f for f in files if not _is_here(f, folder / f.path)]


def own_voices(folder: Path) -> list[str]:
    """The names of voice files that the user put into the folder."""
    files = sorted((folder / "piper").glob("*.onnx"))
    return [f.stem for f in files if f.stem not in PARTS and f.with_suffix(".onnx.json").is_file()]


def is_model_here(folder: Path, name: str) -> bool:
    """Also for a voice of the user's own."""
    return not missing_models(folder, name) if name in PARTS else name in own_voices(folder)


def bytes_left(folder: Path, *parts: str) -> int:
    """How much is still to be downloaded, after what an interrupted download left here."""
    return sum(f.size - _size_of(_partial(folder / f.path)) for f in missing_models(folder, *parts))


def download_models(
    folder: Path,
    *parts: str,
    progress: Progress = lambda *_: None,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> None:
    """Get what is missing. After a lost connection, the next try goes on where this one ended."""
    while not _turn.acquire(timeout=_WAIT_SECONDS):
        if is_cancelled():
            raise DownloadCancelled("Cancelled.")
    try:
        _check_space(folder, parts)
        for file in missing_models(folder, *parts):
            _download(file, folder / file.path, progress, is_cancelled)
    finally:
        _turn.release()


def delete_model(folder: Path, key: str) -> None:
    """Free its space on the disk. What another model here needs as well is kept."""
    others = [m for m in MODELS if m.key != key and not missing_models(folder, m.key)]
    shared = {file for model in others for file in model.files}
    for file in PARTS[key]:
        if file in shared:
            continue
        path = folder / file.path
        try:
            _partial(path).unlink(missing_ok=True)
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as error:
            raise ModelError(f"Could not delete {file.path}: {error.strerror or error}") from error
        with contextlib.suppress(OSError):  # Other models may be in the same folder.
            path.parent.rmdir()


def _is_here(file: ModelFile, path: Path) -> bool:
    if file.archive:  # Unpacked folders appear in one step, so this one is complete.
        return path.is_dir()
    return _size_of(path) == file.size


def _size_of(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def _partial(path: Path) -> Path:
    return path.with_name(path.name + ".part")


def _check_space(folder: Path, parts: tuple[str, ...]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    unpacked = sum(f.size for f in missing_models(folder, *parts) if f.archive) * (_UNPACKED - 1)
    needed = bytes_left(folder, *parts) + unpacked
    free = shutil.disk_usage(folder).free
    if needed and needed + _ROOM_TO_SPARE > free:
        raise ModelError(
            f"There is not enough space on the disk. This needs {needed / 1e9:.1f} GB, and "
            f"{free / 1e9:.1f} GB is free."
        )


def _download(
    file: ModelFile, destination: Path, progress: Progress, is_cancelled: Callable[[], bool]
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = _partial(destination)
    try:
        checksum = _fetch(file, partial, progress, is_cancelled)
    except DownloadCancelled:
        partial.unlink(missing_ok=True)
        raise
    except (OSError, http.client.HTTPException) as error:
        raise ModelError(
            f"Could not download {file.path}: {error}. Try again, and it goes on from there."
        ) from error
    try:
        if checksum != file.sha256:
            raise ModelError(f"{file.path} was damaged during download. Please try again.")
        if file.archive:
            _unpack(partial, destination, file.archive)
        else:
            os.replace(partial, destination)
    except OSError as error:
        raise ModelError(f"Could not save {file.path}: {error}") from error
    finally:
        partial.unlink(missing_ok=True)


def _fetch(
    file: ModelFile, partial: Path, progress: Progress, is_cancelled: Callable[[], bool]
) -> str:
    """Write the file, or the rest of it, and return the checksum of all of it."""
    digest = hashlib.sha256()
    done = _size_of(partial)
    headers = {"User-Agent": "model-downloader"}
    if 0 < done < file.size:
        headers["Range"] = f"bytes={done}-"
    request = urllib.request.Request(file.url, headers=headers)  # noqa: S310 - constant https
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        if goes_on := response.status == 206:  # Not every server can send only the rest.
            with partial.open("rb") as begun:
                while block := begun.read(_BLOCK):
                    digest.update(block)
        else:
            done = 0
        with partial.open("ab" if goes_on else "wb") as output:
            while block := response.read(_BLOCK):
                if is_cancelled():
                    raise DownloadCancelled("Cancelled.")
                output.write(block)
                digest.update(block)
                done += len(block)
                progress(file.path, done, file.size)
    if done < file.size:
        raise ConnectionError("the connection ended too early")
    return digest.hexdigest()


def _unpack(archive: Path, destination: Path, kind: str) -> None:
    unfinished = destination.with_name(destination.name + ".new")
    shutil.rmtree(unfinished, ignore_errors=True)
    try:
        # Never let an archive write outside its own folder. Zip files are always checked.
        safety = {} if kind == "zip" else {"filter": "data"}
        shutil.unpack_archive(archive, unfinished, kind, **safety)
        os.replace(unfinished, destination)
    finally:
        shutil.rmtree(unfinished, ignore_errors=True)
