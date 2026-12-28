"""GPU acceleration: use the card when it works, and never let it stop the assistant."""

import hashlib
import io
import tarfile
import time
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import MODELS
from voiceassist import models
from voiceassist.audio import gpu, transcriber
from voiceassist.audio.gpu import GpuError, graphics_card, load_library
from voiceassist.audio.transcriber import SAMPLE_RATE, Transcriber
from voiceassist.core.assistant import Notice
from voiceassist.core.text import words
from voiceassist.models import ModelError, ModelFile, download_models, missing_models
from voiceassist.ui.downloads import GpuPanel

# --- Falling back to the processor ----------------------------------------------------------


class FakeWhisper:
    """Writes down where it runs. `broken` says what the graphics card complains about."""

    broken = ""
    started: list = []

    model = SimpleNamespace(is_multilingual=False)

    def __init__(self, _folder, seconds, device, compute_type, **_):
        self.device, self.seconds = device, seconds
        self.started.append((device, compute_type))

    def transcribe(self, _audio, **_):
        if self.device == "cuda" and self.broken:
            raise RuntimeError(self.broken)
        segment = type("Segment", (), {"text": f"heard by {self.device}", "no_speech_prob": 0})
        segment.avg_logprob, segment.compression_ratio = 0, 1
        return [segment], None


@pytest.fixture
def whisper(monkeypatch):
    monkeypatch.setattr(FakeWhisper, "broken", "")
    monkeypatch.setattr(FakeWhisper, "started", [])
    monkeypatch.setattr(transcriber, "ShortWindowWhisper", FakeWhisper)
    monkeypatch.setattr(transcriber, "load_library", lambda: None)
    return FakeWhisper


AUDIO = np.zeros(SAMPLE_RATE, np.float32)


def test_software_never_touches_the_card(whisper, monkeypatch):
    monkeypatch.setattr(transcriber, "load_library", lambda: 1 / 0)
    assert Transcriber("x", 6)(AUDIO) == "heard by cpu"
    assert whisper.started == [("cpu", "int8")]


def test_hardware_uses_the_card(whisper):
    notices = []
    listener = Transcriber("x", 6, hardware=True, notify=notices.append)
    assert listener.on_gpu
    assert listener(AUDIO) == listener.preview(AUDIO) == "heard by cuda"
    assert (whisper.started, notices) == ([("cuda", "int8_float16")], [])


@pytest.mark.parametrize("problem", ["library", "card"])
def test_a_card_that_never_works_is_replaced_at_the_start(whisper, monkeypatch, problem):
    if problem == "library":

        def load():
            raise GpuError("No NVIDIA graphics card was found.")

        monkeypatch.setattr(transcriber, "load_library", load)
    else:
        whisper.broken = "CUDA failed with error out of memory"
    notices = []
    listener = Transcriber("x", 6, hardware=True, notify=notices.append)
    assert not listener.on_gpu
    assert listener(AUDIO) == "heard by cpu"
    assert len(notices) == 1
    assert "Using Software instead" in notices[0]


def test_a_card_that_stops_working_loses_no_command(whisper, monkeypatch):
    notices = []
    listener = Transcriber("x", 6, hardware=True, notify=notices.append)
    monkeypatch.setattr(whisper, "broken", "CUDA failed with error unknown error")
    assert listener(AUDIO) == "heard by cpu"
    assert listener(AUDIO) == "heard by cpu"
    assert len(notices) == 1


def test_an_error_on_the_processor_is_not_hidden(whisper, monkeypatch):
    listener = Transcriber("x", 6)
    monkeypatch.setattr(whisper, "transcribe", lambda *_, **__: (_ for _ in ()).throw(RuntimeError))
    with pytest.raises(RuntimeError):
        listener(AUDIO)


@pytest.mark.models
def test_the_setting_decides_and_the_window_is_told(database, whisper):
    from voiceassist.runtime import build_assistant

    build_assistant(database, speak=False)
    whisper.broken = "CUDA failed"
    database.set("compute.device", "hardware")
    events = []
    build_assistant(database, events.append, speak=False)
    assert [device for device, _ in whisper.started] == ["cpu", "cuda", "cpu"]
    assert events == [Notice("CUDA failed. Using Software instead, which is slower.")]


# --- Finding the card and its library -------------------------------------------------------


def test_the_card_is_found_by_name(tmp_path, monkeypatch):
    monkeypatch.setattr(gpu, "_CARDS", tmp_path)
    assert graphics_card() == ""
    with pytest.raises(GpuError, match="No NVIDIA graphics card"):
        load_library()
    (tmp_path / "0000:01:00.0").mkdir()
    (tmp_path / "0000:01:00.0" / "information").write_text("Model: \t\t NVIDIA X 1\nIRQ: 7\n")
    assert graphics_card() == "NVIDIA X 1"


def test_a_missing_library_says_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setenv("VOICEASSIST_MODELS", str(tmp_path))
    monkeypatch.setattr(gpu, "graphics_card", lambda: "NVIDIA X 1")
    monkeypatch.setattr(gpu, "_LIBRARIES", ("libdoesnotexist.so.99",))
    with pytest.raises(GpuError, match="voiceassist setup gpu"):
        load_library()


@pytest.mark.parametrize(
    ("card", "missing", "text", "offered"),
    [
        ("", ["x"], "only Software works on this computer", False),
        ("NVIDIA X 1", ["x"], "Hardware needs one download first", True),
        ("NVIDIA X 1", [], "Ready: NVIDIA X 1.", False),
    ],
)
def test_settings_say_what_is_possible(qtbot, monkeypatch, card, missing, text, offered):
    monkeypatch.setattr("voiceassist.ui.downloads.graphics_card", lambda: card)
    monkeypatch.setattr("voiceassist.ui.downloads.missing_models", lambda *_: missing)
    panel = GpuPanel()
    qtbot.addWidget(panel)
    panel.show()
    assert text in panel.message.text()
    assert panel.download.isVisible() is offered


# --- Downloads that must be unpacked --------------------------------------------------------


def zipped():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("lib/library.so", "code")
        archive.writestr("../outside.txt", "escaped")
    return data.getvalue()


def tarred():
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        entry = tarfile.TarInfo("lib/library.so")
        entry.size, entry.mode = 4, 0o755
        archive.addfile(entry, io.BytesIO(b"code"))
    return data.getvalue()


@pytest.fixture
def offer(tmp_path, monkeypatch):
    """Offer an archive as an optional part, and return the folder to download it to."""

    def make(content, kind, checksum=None):
        source = tmp_path / "source"
        source.write_bytes(content)
        checksum = checksum or hashlib.sha256(content).hexdigest()
        file = ModelFile("tool/v1", source.as_uri(), len(content), checksum, archive=kind)
        monkeypatch.setitem(models.PARTS, "tool", (file,))
        return tmp_path / "models"

    return make


@pytest.mark.parametrize(("content", "kind"), [(zipped(), "zip"), (tarred(), "gztar")])
def test_archives_are_unpacked_into_their_own_folder(offer, content, kind):
    folder = offer(content, kind)
    assert len(missing_models(folder, "tool")) == 1
    download_models(folder, "tool")
    assert missing_models(folder, "tool") == []
    assert (folder / "tool" / "v1" / "lib" / "library.so").read_text() == "code"
    assert [p.name for p in (folder / "tool").iterdir()] == ["v1"]  # nothing left lying around
    assert not (folder / "outside.txt").exists() and not (folder / "tool/outside.txt").exists()


def test_a_tampered_archive_is_never_unpacked(offer):
    folder = offer(zipped(), "zip", checksum="0" * 64)
    with pytest.raises(ModelError, match="damaged"):
        download_models(folder, "tool")
    assert list((folder / "tool").iterdir()) == []


# --- The real card --------------------------------------------------------------------------


@pytest.mark.models
@pytest.mark.gpu
def test_the_real_card_is_fast_and_hears_the_same(commands):
    from test_speech import speak
    from voiceassist.audio.speaker import Speaker

    speaker = Speaker(MODELS / "piper" / "en_US-hfc_female-medium.onnx")
    said = ["Ana, next slide please.", "Ana, close the presentation.", "Ana, go to slide five."]
    clips = [speak(speaker, text).astype(np.float32) for text in said]
    heard = []
    for hardware in (False, True):
        listener = Transcriber(MODELS / "whisper-small.en", 6, hardware)
        listener.set_expected_phrases("Ana", [p for c in commands for p in c.phrases])
        assert listener.on_gpu is hardware
        heard.append([words(listener(clip)) for clip in clips])  # A comma makes no difference.
    assert heard[0] == heard[1]
    times = []
    for _ in range(7):
        start = time.perf_counter()
        listener(clips[0])
        times.append(time.perf_counter() - start)
    assert sorted(times)[3] <= 0.150
