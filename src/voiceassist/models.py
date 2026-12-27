"""Downloads the speech and matching models. This is the only part that uses the internet."""

import hashlib
import os
import shutil
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_HUB = "https://huggingface.co"
_WHISPER = (
    f"{_HUB}/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f"
)
_TINY = f"{_HUB}/Systran/faster-whisper-tiny.en/resolve/0d3d19a32d3338f10357c0889762bd8d64bbdeba"
_PIPER = (
    f"{_HUB}/rhasspy/piper-voices/resolve/6f75de497640247e030d7607ac2a5fe335b6f8e9"
    "/en/en_US/hfc_female/medium"
)
_MINILM = f"{_HUB}/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9"
_WESPEAKER = (
    f"{_HUB}/Wespeaker/wespeaker-voxceleb-resnet34/resolve/ff1ac5bca8ef11e90662b879aa923979e0bd277b"
)
_CUBLAS = (
    "https://files.pythonhosted.org/packages/7b/ea"
    "/9b6c36aef90766eebb4763aded157039e797ae9789c9c216e960d1d3cd47"
    "/nvidia_cublas_cu12-12.9.3.13-py3-none-manylinux_2_27_x86_64.whl"
)
# llama.cpp 1.2.0, which runs language models. Vulkan works with graphics cards of any brand.
_LLAMA = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b13368"
    "/llama-b13368-bin-ubuntu-vulkan-x64.tar.gz"
)
_QWEN = f"{_HUB}/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae"

Progress = Callable[[str, int, int], None]


class ModelError(RuntimeError):
    """A model is missing or could not be downloaded."""


@dataclass(frozen=True)
class ModelFile:
    path: str
    url: str
    size: int
    sha256: str
    archive: str = ""  # "zip" or "gztar": unpacked, so that path is a folder


# Exact versions and checksums, so everyone gets the same files that were tested.
MODEL_FILES: tuple[ModelFile, ...] = (
    ModelFile(
        "whisper-small.en/config.json",
        f"{_WHISPER}/config.json",
        2_657,
        "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae",
    ),
    ModelFile(
        "whisper-small.en/tokenizer.json",
        f"{_WHISPER}/tokenizer.json",
        2_128_466,
        "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    ),
    ModelFile(
        "whisper-small.en/vocabulary.txt",
        f"{_WHISPER}/vocabulary.txt",
        422_309,
        "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    ),
    ModelFile(
        "whisper-small.en/model.bin",
        f"{_WHISPER}/model.bin",
        483_545_366,
        "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a",
    ),
    ModelFile(
        "whisper-tiny.en/config.json",
        f"{_TINY}/config.json",
        2_317,
        "14b1b421a90349bc551b881461426b561a874049cb9e4c4864f2ca384f6a7cc5",
    ),
    ModelFile(
        "whisper-tiny.en/tokenizer.json",
        f"{_TINY}/tokenizer.json",
        2_128_466,
        "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    ),
    ModelFile(
        "whisper-tiny.en/vocabulary.txt",
        f"{_TINY}/vocabulary.txt",
        422_309,
        "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    ),
    ModelFile(
        "whisper-tiny.en/model.bin",
        f"{_TINY}/model.bin",
        75_537_502,
        "1a5afae06a4db91c975c9a9d78be5cc110ee4ea022ad57d55492e4550e936b2a",
    ),
    ModelFile(
        "piper/en_US-hfc_female-medium.onnx",
        f"{_PIPER}/en_US-hfc_female-medium.onnx",
        63_221_984,
        "5b3d6e36a33a1eb0e50b54900c229127e3059400885eb5e8f128ff04b31cd73c",
    ),
    ModelFile(
        "piper/en_US-hfc_female-medium.onnx.json",
        f"{_PIPER}/en_US-hfc_female-medium.onnx.json",
        6_385,
        "8c7ed7408e7a37602ad6aff4785f44ecb69616b0153ec6a23e920713eba51fac",
    ),
    ModelFile(
        "minilm/model_quantized.onnx",
        f"{_MINILM}/onnx/model_quantized.onnx",
        22_972_370,
        "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    ),
    ModelFile(
        "minilm/tokenizer.json",
        f"{_MINILM}/tokenizer.json",
        711_661,
        "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
    ),
)


# Needed only by features that are off at first, so the app starts without them.
EXTRA_FILES: dict[str, tuple[ModelFile, ...]] = {
    "recognition": (
        ModelFile(
            "recognition/voxceleb_resnet34.onnx",
            f"{_WESPEAKER}/voxceleb_resnet34.onnx",
            26_534_127,
            "9fea6516d7ad6bf0a76c7689f5a49b65d330fad6dde96c91bb4435ffbfe056a1",
        ),
    ),
    "gpu": (
        ModelFile(
            "gpu/cublas-12.9.3",
            _CUBLAS,
            581_217_458,
            "d7d51055f161b317c7105ddaae90e71eda059026074ffef93cf7cde2886bfe72",
            archive="zip",
        ),
    ),
    "language": (
        ModelFile(
            "language/llama.cpp-1.2.0",
            _LLAMA,
            29_003_767,
            "cf3808175fe69d93f2b5283a9585638603cb61a7b4e6bb7e03fc2f8994ebddd5",
            archive="gztar",
        ),
        ModelFile(
            "language/Qwen3.5-2B-Q4_K_M.gguf",
            f"{_QWEN}/Qwen3.5-2B-Q4_K_M.gguf",
            1_280_835_840,
            "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
        ),
    ),
}


def missing_models(folder: Path, extra: str = "") -> list[ModelFile]:
    """Fast check by size. Checksums are verified once, at download time."""
    files = EXTRA_FILES[extra] if extra else MODEL_FILES
    return [f for f in files if not _is_here(f, folder / f.path)]


def download_models(folder: Path, progress: Progress = lambda *_: None, extra: str = "") -> None:
    for file in missing_models(folder, extra):
        _download(file, folder / file.path, progress)


def _is_here(file: ModelFile, path: Path) -> bool:
    if file.archive:  # Unpacked folders appear in one step, so this one is complete.
        return path.is_dir()
    return path.is_file() and path.stat().st_size == file.size


def _download(file: ModelFile, destination: Path, progress: Progress) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    digest = hashlib.sha256()
    done = 0
    try:
        request = urllib.request.Request(  # noqa: S310 - constant https addresses
            file.url, headers={"User-Agent": "model-downloader"}
        )
        with (
            urllib.request.urlopen(request, timeout=30) as response,  # noqa: S310
            partial.open("wb") as output,
        ):
            while block := response.read(1 << 18):
                output.write(block)
                digest.update(block)
                done += len(block)
                progress(file.path, done, file.size)
        if digest.hexdigest() != file.sha256:
            raise ModelError(f"{file.path} was damaged during download. Please try again.")
        if file.archive:
            _unpack(partial, destination, file.archive)
        else:
            os.replace(partial, destination)
    except OSError as error:
        raise ModelError(f"Could not download {file.path}: {error}") from error
    finally:
        partial.unlink(missing_ok=True)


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
