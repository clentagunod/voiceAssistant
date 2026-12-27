"""Finds the NVIDIA graphics card and the library that speech recognition needs to use it."""

import ctypes
from pathlib import Path

from voiceassist.models import EXTRA_FILES
from voiceassist.paths import models_dir

_CARDS = Path("/proc/driver/nvidia/gpus")
_LIBRARIES = ("libcublasLt.so.12", "libcublas.so.12")  # in this order: the second needs the first


class GpuError(RuntimeError):
    """The graphics card cannot be used. The message says why."""


def graphics_card() -> str:
    """The NVIDIA card's name, or "" if there is none or its driver is missing."""
    for file in _CARDS.glob("*/information"):
        for line in file.read_text().splitlines():
            field, _, value = line.partition(":")
            if field == "Model":
                return value.strip()
    return ""


def load_library() -> None:
    """Load NVIDIA's maths library, which its driver does not include.

    CTranslate2 asks for it by name later on, and then gets the copy that is already loaded.
    """
    if not graphics_card():
        raise GpuError("No NVIDIA graphics card was found.")
    folder = models_dir() / EXTRA_FILES["gpu"][0].path / "nvidia" / "cublas" / "lib"
    for name in _LIBRARIES:
        own = folder / name
        try:
            ctypes.CDLL(str(own) if own.is_file() else name, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            raise GpuError(
                "The library for the graphics card is not downloaded yet. Get it in Settings, "
                "or run: voiceassist setup gpu"
            ) from None
